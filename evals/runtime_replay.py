"""Offline replay. Pass --root to measure a second checkout with this exact driver."""
import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import platform
import subprocess
import statistics
import sys
import tempfile
import time
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--repeats", type=int, default=21)
parser.add_argument("--workers", type=int, default=4)
parser.add_argument("--output", type=Path)
args = parser.parse_args()
root = args.root.resolve()
sys.path.insert(0, str(root))

from anthropic.types import TextBlock, ToolUseBlock
from components.command_runner import ToolResult
from components.compactor import auto_compact, microcompact, estimate_tokens
from core.loop import AgentLoop
from tools.base import BASE_TOOLS, set_workdir, create_handlers

HAS_JOURNAL = (root / "components/runtime_store.py").exists()
if HAS_JOURNAL:
    from components.runtime_store import ARTIFACT_TOOL, RuntimeStore


def inventory(folder):
    """Build real entry points without opening a model connection or reading user credentials."""
    os.environ.update(LLM_PROVIDER="ollama", OLLAMA_API_KEY="offline",
                      GITHUB_MCP_TOKEN="", AGENT_WORKDIR=str(folder))
    from components.config import Config
    from core.bootstrap import create_agent, PROFILES
    from tools import get_all_tools
    import api_server
    from api import agent_core
    from unittest.mock import patch

    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    table = {"local": sorted(t["name"] for t in get_all_tools())}

    def capture(name, agent):
        names = {t["name"] for t in agent.tools}
        handlers = {k for k, v in agent.tool_handlers.items() if callable(v)}
        internal = {"choices"} if name == "web" else set()
        if agent.tool_loader:
            internal.add("load_tools")
        if HAS_JOURNAL:
            internal.add("read_artifact")
        table[name] = dict(declared=sorted(names), registered=sorted(handlers),
                           internal=sorted(names & internal), unbound=sorted(names-handlers-internal))

    for profile in (*PROFILES, None):
        capture(profile or "interactive", create_agent(Config(workdir=folder), NS(), profile=profile).agent)
    with patch.object(agent_core, "Anthropic", return_value=NS()):
        agent_core.init_agent(str(folder))
    capture("web", api_server.agent_instance)
    return table


def user(content):
    return {"role": "user", "content": content}


def history(count, notices):
    messages = [user("ONLY_ANALYZE")]
    for i in range(count):
        call = ToolUseBlock(type="tool_use", name="read_file", id=str(i), input={"path": f"f{i}"})
        output = ToolResult("failed", is_error=True, exit_code=1,
                            stdout="." * 2000, stderr="FAILURE_A").model_content() if i == 0 else "ok"
        messages.extend([{"role": "assistant", "content": [call]},
                         user([dict(type="tool_result", tool_use_id=call.id,
                                    content=output, is_error=(i == 0))])])
    messages.extend(user(f"<background-results>{n}</background-results>") for n in range(notices))
    messages.extend([{"role": "assistant", "content": "initial findings"}, user("continue")])
    return messages


def compaction(folder):
    totals = dict(cases=0, paired=0, original_intact=0, diagnostic_available=0, diagnostic_in_view=0)
    for n in (6, 7, 8, 10, 12, 16):
        for notices in range(4):
            messages = history(n, notices)
            raw = deepcopy(messages)
            sent = []
            def summarize(**kw):
                sent.append(kw["messages"][0]["content"])
                return NS(content=[NS(text="fixed summary")])
            client = NS(_transcript_dir=folder, messages=NS(create=summarize))
            view = microcompact(messages)
            out = auto_compact(client, "fixture", messages if view is None else view)
            assert sent and len(out) < len(raw)
            calls, results = [], []
            for message in out:
                if isinstance(message["content"], list):
                    for block in message["content"]:
                        if hasattr(block, "model_dump"):
                            block = block.model_dump()
                        if block["type"] == "tool_use":
                            calls.append(block["id"])
                        if block["type"] == "tool_result":
                            results.append(block["tool_use_id"])
            totals["cases"] += 1
            totals["diagnostic_in_view"] += int("FAILURE_A" in str(out))
            totals["paired"] += int(bool(calls) and calls == results)
            totals["original_intact"] += int(raw == messages)
            totals["diagnostic_available"] += int("FAILURE_A" in sent[0] or "FAILURE_A" in str(out))
    return totals


class Script:
    def __init__(self, blocks, *, snapshot=False):
        self.snapshot = snapshot
        self.blocks = blocks
        self.requests = []

    @contextlib.contextmanager
    def stream(self, **kwargs):
        self.requests.append(deepcopy(kwargs) if self.snapshot else kwargs)
        content = self.blocks if len(self.requests) == 1 else [TextBlock(type="text", text="Done.")]
        stop = "tool_use" if content[0].type == "tool_use" else "end_turn"
        response = NS(content=content, usage=None, stop_reason=stop)
        class Stream:
            def __iter__(self):
                return iter(NS(type="text", text=b.text) for b in content if b.type == "text")

            def get_final_message(self):
                return response
        yield Stream()


def replay(blocks, *, plan=False, delay=0, size=0, workspace=None, files=False):
    script = Script(blocks)
    entered = []
    def handle(**kw):
        entered.append(kw["path"])
        if delay:
            time.sleep(delay)
        return "." * size + f"END_{kw['path']}"
    events = []
    definitions = deepcopy(BASE_TOOLS)
    if workspace and HAS_JOURNAL:
        definitions.append(ARTIFACT_TOOL)
    handlers = {"read_file": handle, "write_file": handle}
    if files:
        set_workdir(workspace)
        handlers = create_handlers(config=NS(workdir=workspace))
    agent = AgentLoop(client=NS(messages=script), system="test", model="offline",
                      tools=definitions, tool_handlers=handlers,
                      bg=NS(drain=lambda *_: []), bus=NS(read_inbox=lambda _: []),
                      event_callback=events.append)
    agent.read_workers = args.workers
    if workspace:
        agent.workspace = workspace
    started = time.perf_counter()
    agent.run([user("inspect")], plan_mode=plan)
    ms = (time.perf_counter() - started) * 1000
    assert events[-1]["outcome"] == "completed" and len(script.requests) == 2
    second = script.requests[1]
    return entered, ms, second, agent.session_id if HAS_JOURNAL else None



def staged_probe(folder, reads):
    """Fixed history and fixed model output. No new production flag bypasses policy."""
    stages = ("B", "C", "D") if HAS_JOURNAL else ("A",)
    rows = {}
    for stage in stages:
        script = Script(reads, snapshot=True)
        summaries = []
        def summarize(**request):
            summaries.append(estimate_tokens(request["messages"]))
            return NS(content=[NS(text="fixed summary")], usage=None)
        script.create = summarize
        messages = history(10, 1)
        for i in range(1, 10):
            messages[2*i+2]["content"][0]["content"] = str(i) * 3000
        original = deepcopy(messages)
        definitions = deepcopy(BASE_TOOLS)
        if stage in {"C", "D"}:
            definitions.append(ARTIFACT_TOOL)
        events = []
        agent = AgentLoop(client=NS(messages=script), system="test", model="offline",
                          tools=definitions, tool_handlers={"read_file": lambda path, **_: "."*12000+path},
                          bg=NS(drain=lambda *_: []), bus=NS(read_inbox=lambda _: []),
                          event_callback=events.append, token_threshold=4000 if stage == "D" else 100000)
        if stage in {"C", "D"}:
            agent.workspace = folder
        agent.read_workers = 1
        agent.run(messages)
        assert events[-1]["outcome"] == "completed" and len(script.requests) == 2
        requests = [estimate_tokens({k: r[k] for k in ("system", "tools", "messages")})
                    for r in script.requests]
        last = str(script.requests[-1]["messages"])
        rows[stage] = dict(requests=requests, summary_inputs=summaries,
                           estimated_total_input=sum(requests)+sum(summaries),
                           diagnostic_in_view="FAILURE_A" in last, constraint_in_view="ONLY_ANALYZE" in last,
                           original_intact=messages[:len(original)] == original)
    return rows


def measure(folder):
    reads = [ToolUseBlock(type="tool_use", id=str(i), name="read_file", input={"path": f"f{i}"})
             for i in range(4)]
    writes = [ToolUseBlock(type="tool_use", id=str(i), name="write_file",
                           input={"path": f"f{i}", "content": "mock"}) for i in range(4)]
    denied = replay(writes, plan=True)[0]
    valid = replay(reads, plan=True)[0]
    malformed = replay([ToolUseBlock(type="tool_use", id="bad", name="read_file", input={"path": 3})])[0]
    times = []
    logged_times = []
    for i in range(args.repeats + 1):
        entered, ms, _, _ = replay(reads, delay=.010)
        assert sorted(entered) == ["f0", "f1", "f2", "f3"]
        entered, logged, _, _ = replay(reads, delay=.010, workspace=folder)
        assert sorted(entered) == ["f0", "f1", "f2", "f3"]
        if i:
            times.append(round(ms, 3))
            logged_times.append(round(logged, 3))

    # Include both real workspace I/O and journal writes in a separate latency probe.
    workspace = folder / "files"
    workspace.mkdir()
    for i in range(4):
        (workspace / f"f{i}").write_text(f"original-{i}")
    file_times = []
    for i in range(args.repeats + 1):
        _, ms, req, _ = replay(reads, workspace=workspace, files=True)
        assert all(f"original-{j}" in str(req["messages"]) for j in range(4))
        if i:
            file_times.append(round(ms, 3))
    replay(writes, plan=True, workspace=workspace, files=True)
    changed = [i for i in range(4) if (workspace / f"f{i}").read_text() != f"original-{i}"]

    def size_probe():
        _, _, request, session = replay(reads, size=12000, workspace=folder)
        assert all(f"END_f{i}" in str(request["messages"]) for i in range(4))
        if HAS_JOURNAL:
            store = RuntimeStore(folder, session)
            for i, part in enumerate(store.restore()[1][2]["content"]):
                ref = json.loads(part["content"])["artifact_id"]
                assert store.read_artifact(ref, offset=12000) == f"END_f{i}"
        return estimate_tokens({k: request[k] for k in ("system", "tools", "messages")})
    return dict(compaction=compaction(folder), staged=staged_probe(folder, reads),
                plan_write_entered=len(denied),
                plan_files_changed=changed, local_file_batch_ms=file_times,
                logged_batch_ms=logged_times, logged_median_ms=statistics.median(logged_times),
                logged_p95_ms=sorted(logged_times)[math.ceil(len(logged_times)*.95)-1],
                local_median_ms=statistics.median(file_times),
                local_p95_ms=sorted(file_times)[math.ceil(len(file_times)*.95)-1],
                plan_read_entered=len(valid), invalid_entered=len(malformed),
                large_request_estimate=size_probe(), batch_ms=times, median_ms=statistics.median(times),
                p95_ms=sorted(times)[math.ceil(len(times)*.95)-1], inventory=inventory(folder / "repo"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        data = measure(Path(tmp))
    digest = hashlib.sha256()
    for folder in ("core", "tools", "components", "api"):
        for file in sorted((root / folder).rglob("*.py")):
            digest.update(file.relative_to(root).as_posix().encode())
            digest.update(file.read_bytes().replace(b"\r\n", b"\n"))
    for name in ("agent.py", "agent_cli.py", "api_server.py"):
        digest.update((root / name).read_bytes().replace(b"\r\n", b"\n"))
    data.update(source_hash=digest.hexdigest(), python=platform.python_version(), system=platform.system(),
                workers_requested=args.workers,
                driver_hash=hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest())
    result = json.dumps(data, indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    print(result)
