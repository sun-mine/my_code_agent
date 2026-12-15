import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals.terminal_bench.analyze import report
from evals.terminal_bench.runner import main


def test_commands(capsys, monkeypatch):
    monkeypatch.setattr("evals.terminal_bench.runner.load_environment", lambda: None)
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-for-test")
    assert main(["run", "--dry-run", "--model", "demo"]) == 0
    line = capsys.readouterr().out
    assert "-l 1" in line and "terminal-bench/terminal-bench@5" in line
    assert "secret-for-test" not in line
    assert main(["run", "--dry-run", "--task", "terminal-bench/vf2-speedup-networkx",
                 "--model", "demo"]) == 0
    assert "-i terminal-bench/vf2-speedup-networkx" in capsys.readouterr().out
    assert main(["oracle", "--dry-run"]) == 0
    assert "-a oracle" in capsys.readouterr().out
    assert main(["run", "--dry-run", "--mode", "ablation", "--task", "fixed", "--model", "demo"]) == 0
    assert capsys.readouterr().out.count("-i '*/fixed'") == 4


def test_report_uses_verifier(tmp_path):
    for i, score in enumerate((0, 1, 0)):
        path = tmp_path / str(i)
        path.mkdir()
        (path / "result.json").write_text(json.dumps({
            "task_name": "<task>", "agent_result": {"metadata": {"outcome": "completed"}},
            "verifier_result": {"rewards": {"reward": score}}, "reward_valid": True}))
    stats = report(tmp_path)
    assert stats["pass@1"] == 0.333333 and stats["pass@3"] == 1
    assert "&lt;task&gt;" in (tmp_path / "report.html").read_text()
    (path / "result.json").write_text(json.dumps({
        "task_name": "bad", "exception_info": {"exception_type": "TimeoutError"}}))
    stats = report(tmp_path)
    assert stats["errors"] == 1 and stats["pass@1"] is None
    failure_log = (tmp_path / "failures.log").read_text()
    assert "题目：bad" in failure_log
    assert "Harbor 异常：TimeoutError" in failure_log
    assert "得分 0" in failure_log
    assert "得分 1" not in failure_log


def test_installed_agent(tmp_path, monkeypatch):
    pytest.importorskip("harbor")
    from harbor.agents.factory import AgentFactory
    from harbor.models.trial.config import AgentConfig
    from harbor.models.agent.context import AgentContext
    from evals.terminal_bench.adapter import HOME
    cfg = AgentConfig(name="evals.terminal_bench.adapter:MyCodeAgent",
                      model_name="test", skip_model_parsing=True, kwargs={"profile": "files"})
    AgentFactory.run_preflight(cfg)
    agent = AgentFactory.create_agent_from_config(cfg, logs_dir=tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "custom")
    monkeypatch.setenv("CUSTOM_API_KEY", "fake-key")
    monkeypatch.setenv("CUSTOM_BASE_URL", "https://example.invalid")
    monkeypatch.delenv("TB_CONTAINER_BASE_URL", raising=False)
    prompt = "'\n$(touch wrong)"
    calls = []

    class Sandbox:
        async def exec(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(return_code=0, stdout="", stderr="")

        async def upload_dir(self, src, dest):
            assert dest == HOME
            assert all(p.suffix == ".py" for p in src.rglob("*") if p.is_file())
            assert (src / "core/loop.py").is_file()
            subprocess.run([sys.executable, "-E", "-s", str(src / "agent_cli.py"), "--help"],
                           cwd=tmp_path, check=True)

        async def upload_file(self, src, dest):
            assert src.read_text() == prompt

    env = Sandbox()
    context = AgentContext()
    asyncio.run(agent.setup(env))
    asyncio.run(agent.run(prompt, env, context))
    assert all("fake-key" not in c["command"] and prompt not in c["command"] for c in calls)
    assert calls[-1]["env"]["CUSTOM_API_KEY"] == "fake-key"
    assert "--profile files" in calls[-1]["command"]
    (tmp_path / "metrics.json").write_text(json.dumps(dict(llm_calls=1, input_tokens=10,
                                            output_tokens=4, cache_tokens=5)))
    agent.populate_context_post_run(context)
    assert context.n_input_tokens == 10 and context.n_output_tokens == 4


def test_cli_real_loop(tmp_path, monkeypatch):
    import agent_cli
    from anthropic.types import TextBlock, ToolUseBlock
    from tools.base import get_workdir, set_workdir
    from contextlib import nullcontext
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_API_KEY", "demo-secret")
    monkeypatch.setenv("OLLAMA_MODEL", "test")
    scripts = [
        ToolUseBlock(id="id", type="tool_use", name="write_file",
                     input={"path": "answer.txt", "content": "42"}),
        TextBlock(type="text", text="Done."),
    ]

    class Stream:
        def __init__(self, block):
            self.block = block

        def __iter__(self):
            return iter([self.block] if self.block.type == "text" else [])

        def get_final_message(self):
            return SimpleNamespace(content=[self.block], usage=SimpleNamespace(input_tokens=4,
                output_tokens=3, cache_read_input_tokens=2),
                stop_reason="tool_use" if self.block.type == "tool_use" else "end_turn")

    class Client:
        def with_options(self, **kw):
            return self

        def stream(self, **kw):
            assert "OLLAMA_API_KEY" not in os.environ
            assert {t["name"] for t in kw["tools"]} >= {"write_file", "lookup_symbol"}
            return nullcontext(Stream(scripts.pop(0)))

    client = Client()
    client.messages = client
    monkeypatch.setattr(agent_cli, "Anthropic", lambda **kwargs: nullcontext(client))
    before = get_workdir()
    try:
        assert agent_cli.main(["--installed", "--prompt", "Write answer.txt", "--output", "m.json"]) == 0
    finally:
        set_workdir(before)
    assert (tmp_path / "answer.txt").read_text() == "42"
    data = json.loads((tmp_path / "m.json").read_text())
    assert data["input_tokens"] == 12 and data["output_tokens"] == 6
    assert data["tool_calls"] == 1 and data["outcome"] == "completed"


def test_real_sdk_stream_without_network(tmp_path):
    from anthropic import Anthropic
    import httpx2
    from evals.terminal_bench.metrics import MeteredClient, Record

    def respond(request):
        message = dict(id="m", type="message", role="assistant", content=[], model="demo",
                       stop_reason=None, stop_sequence=None, usage={"input_tokens": 8, "output_tokens": 0})
        events = [
            dict(type="message_start", message=message),
            dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
            dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text="done")),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta=dict(stop_reason="end_turn", stop_sequence=None),
                 usage=dict(output_tokens=2)),
            dict(type="message_stop"),
        ]
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())

    record = Record(tmp_path / "metrics.json", "fake-secret")
    http = httpx2.Client(transport=httpx2.MockTransport(respond), trust_env=False)
    with Anthropic(api_key="fake-secret", http_client=http) as sdk:
        client = MeteredClient(sdk, record).with_options(timeout=5, max_retries=0)
        with client.messages.stream(model="demo", messages=[{"role": "user", "content": "hello"}],
                                    max_tokens=16) as stream:
            list(stream)
            assert stream.get_final_message().content[0].text == "done"
    assert record.data["llm_calls"] == 1
    assert (record.data["input_tokens"], record.data["output_tokens"]) == (8, 2)
