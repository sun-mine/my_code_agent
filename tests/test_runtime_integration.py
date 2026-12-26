"""Deterministic integration fixtures. No provider, external repo or network."""
import contextlib
import json
import threading
import time
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from anthropic.types import TextBlock, ToolUseBlock

from components.command_runner import CancellationToken, ToolResult, run_command
from components.compactor import auto_compact, microcompact, safe_cut
from components.memory_manager import MemoryManager
from components.runtime_store import ARTIFACT_TOOL, RuntimeStore, digest
from components.session_store import SessionStore
from core.context_runtime import MemoryProvider
from core.loop import AgentLoop
from core.subagent import run_subagent
from core.tool_runtime import ToolExecutor, ToolStep, offload, ordered_batch
from tools import base, memory


def call(name, call_id="id", **data):
    return ToolUseBlock(type="tool_use", id=call_id, name=name, input=data)


def user(content):
    return {"role": "user", "content": content}


class Script:
    def __init__(self, *steps):
        self.steps = iter(steps)
        self.requests = []

    @contextlib.contextmanager
    def stream(self, **request):
        self.requests.append(deepcopy(request))
        response = next(self.steps)
        if isinstance(response, str):
            response = [TextBlock(type="text", text=response)]

        class Stream:
            def __iter__(self):
                return (NS(type="text", text=b.text) for b in response if b.type == "text")

            def get_final_message(self):
                return NS(content=response, usage=None,
                          stop_reason="tool_use" if response[0].type == "tool_use" else "end_turn")
        yield Stream()


def setup_agent(root, *steps, **options):
    client = NS(messages=Script(*steps))
    events = []
    definitions = options.pop("tools", [t for t in base.BASE_TOOLS if t["name"] != "load_tools"])
    handlers = options.pop("handlers", base.create_handlers(config=NS(workdir=root)))
    agent = AgentLoop(client, "offline", "test", definitions, handlers,
                      NS(drain=lambda *_: []), NS(read_inbox=lambda *_: []),
                      workspace=root, event_callback=events.append, **options)
    return agent, events, client.messages


def execute(agent, messages=None, **options):
    if messages is None:
        messages = [user("inspect")]
    agent.run(messages, **options)
    return messages


def test_plan_checks_actual_dispatch_and_preserves_permitted_call(tmp_path):
    (tmp_path / "a").write_text("original")
    agent, events, _ = setup_agent(tmp_path, [
        call("write_file", "one", path="a", content="changed"),
        call("read_file", "two", path="a")], "done")
    history = execute(agent, plan_mode=True)
    assert (tmp_path / "a").read_text() == "original"
    assert [p["is_error"] for p in history[2]["content"]] == [True, False]
    assert [e["name"] for e in events if e["type"] == "tool_start"] == ["read_file"]
    assert [e["status"] for e in events if e["type"] == "tool_resolved"] == ["unavailable", "success"]
    assert len({e["event_id"] for e in events}) == len(events)


def test_explore_blocks_shell_and_write(tmp_path, monkeypatch):
    seen = []
    for name in ("write_file", "bash", "read_file"):
        monkeypatch.setitem(base.BASE_HANDLERS, name, lambda **kw: seen.append(kw) or "ok")
    client = NS(messages=Script([
        call("write_file", path="a", content="bad"), call("bash", "b", command="dummy"),
        call("read_file", "r", path="ok")], "done"))
    assert run_subagent(client, "offline", "explore") == "done"
    assert len(seen) == 1 and seen[0]["path"] == "ok"
    assert not {"bash", "write_file"} & {t["name"] for t in client.messages.requests[0]["tools"]}


def test_loading_next_step_and_schema_feedback(tmp_path):
    seen = []
    def loader(categories):
        if categories != ["memory"]:
            return [], {}
        return memory.get_tools(), {"memory_recall": lambda **kw: seen.append(kw) or "hit"}

    recall = call("memory_recall", "r", category="config", key="x")
    agent, events, recordings = setup_agent(tmp_path,
        [call("load_tools", categories=["memory"])],
        [call("load_tools", categories="missing")],
        [call("load_tools", categories="memory"), recall], [recall], "done",
        tools=base.BASE_TOOLS, tool_loader=lambda cats: (
            [x for x in loader(cats)[0] if x["name"] == "memory_recall"], loader(cats)[1]))
    execute(agent)
    assert len(seen) == 1
    assert events[-1]["outcome"] == "completed"
    assert [e["status"] for e in events if e["type"] == "tool_resolved"] == [
        "invalid", "unavailable", "success", "unavailable", "success"]
    assert "memory_recall" in {t["name"] for t in recordings.requests[3]["tools"]}


def test_approval_revocation_and_injected_input(tmp_path):
    def revoke(*_):
        agent.tool_handlers["write_file"] = lambda **kw: pytest.fail("replacement was invoked")
        return True
    agent, events, _ = setup_agent(tmp_path,
        [call("read_file", path="x", _run_id="fake"),
         call("write_file", "write", path="out", content="oops")], "done", approval_callback=revoke)
    execute(agent)
    assert [e["status"] for e in events if e["type"] == "tool_resolved"] == ["invalid", "revoked"]
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("xml,body,expected", [
    (False, "<read_file>demo</read_file>", 0),
    (True, "Example:\n" + chr(96)*3 + "xml\n<read_file>demo</read_file>", 0),
    (True, "<read_file>demo</read_file>", 1),
    (True, "<read_file>demo</read_file> is an example", 0),
])
def test_xml_is_explicit_only(tmp_path, xml, body, expected):
    agent, events, _ = setup_agent(tmp_path, body, "done", xml_tools=xml)
    execute(agent)
    assert sum(ev["type"] == "tool_start" for ev in events) == expected


def test_budget_sees_tools_inbox_and_provider(tmp_path):
    agent, events, script = setup_agent(tmp_path, "never", context_window=4000)
    agent.bus.read_inbox = lambda _: ["x"*22000]
    execute(agent)
    assert not script.requests and events[-1]["stop_reason"] == "context_window"
    assert agent.last_context["tool_tokens"] > 0
    assert agent.last_context["estimated_tokens"] > agent.context_window


def test_raw_history_keeps_large_diagnostics_across_compaction(tmp_path):
    sent = []
    def summarize(**kw):
        sent.append(kw)
        return NS(content=[NS(text="summary")])
    client = NS(messages=NS(create=summarize))
    h = [user("ONLY_ANALYZE"), {"role": "assistant", "content": "x"*65001}]
    for round_ in range(3):
        for i in range(6):
            key = f"{round_}-{i}"
            h.append({"role": "assistant", "content": [call("read_file", key, path="a")]})
            h.append(user([dict(type="tool_result", tool_use_id=key, is_error=True,
                                content=json.dumps(dict(stdout="x"*2100, stderr="FAILURE_A")))]))
        h.extend([user("<background-results>hi"), {"role": "assistant", "content": "ok"}, user("next")])
        saved = deepcopy(h)
        view = microcompact(h)
        assert h == saved and microcompact(view) == view
        assert safe_cut(view)
        h = auto_compact(client, "offline", view)
        assert len(h) < len(view)
        assert "ONLY_ANALYZE" in str(h) and "FAILURE_A" in str(h)
        assert safe_cut(h, keep=0) == len(h)


def test_read_artifact_scoped_and_tamper_detected(tmp_path):
    a = RuntimeStore(tmp_path, "a")
    b = RuntimeStore(tmp_path, "b")
    data = "password=topsecret\n" + "x"*6000 + "\nlast"
    out = offload(a, "op", ToolResult(data))
    assert "topsecret" not in out.model_content()
    assert "topsecret" not in a.read_artifact(out.artifact_id)
    assert a.read_artifact(out.artifact_id, start=3) == "last"
    assert b.read_artifact(out.artifact_id).is_error
    (a.root / out.artifact_id).write_text("changed")
    assert a.read_artifact(out.artifact_id).is_error
    a.max_bytes = 10
    assert offload(a, "other", data).artifact_status == "over_limit"


def test_command_result_captured_before_first_cut(tmp_path):
    import sys
    raw = run_command(f'"{sys.executable}" -c "print(1234567890); print(123)"',
                      cwd=tmp_path, output_limit=4)
    store = RuntimeStore(tmp_path, "s")
    assert "1234567890" not in raw.stdout
    assert raw.original_streams[0].endswith("123\n")
    raw.original_streams = ("q"*51000 + "\nend", "diagnostic")
    short = offload(store, "call", raw)
    assert short.exit_code == 0 and "diagnostic" in short.stderr
    assert store.read_artifact(short.artifact_id, start=3, limit=1) == "end"


def test_recovery_preserves_pending_operations_after_restart(tmp_path):
    web = SessionStore(tmp_path / ".agent" / "sessions")
    first = user("inspect")
    session = web.create(workdir=str(tmp_path), history=[first])["id"]
    journal = RuntimeStore(tmp_path, session)
    args = {"path": "x", "content": "y"}
    outstanding = {"role": "assistant", "content": [call("write_file", **args)]}
    journal.checkpoint("run", [first, outstanding], 0)
    assert journal.begin("run", "op", digest(["write_file", args]))
    restored = SessionStore(web.directory).get(session)
    assert restored["history"][-1]["content"][0]["is_error"]
    assert restored["unconfirmed_operations"] == ["op"]
    agent, events, _ = setup_agent(tmp_path, [call("write_file", **args)], "done")
    execute(agent, restored["history"] + [user("continue")], session_id=session)
    assert "unknown" in [e.get("status") for e in events]
    assert not (tmp_path / "x").exists()
    journal.finish("operator", "op", "confirmed")
    assert not journal.pending()


def test_checkpoint_delta_and_replay_never_dispatch(tmp_path):
    journal = RuntimeStore(tmp_path, "s")
    messages = [user("read")]
    seq = journal.checkpoint("r", messages, 0)
    messages.append({"role":"assistant", "content":[call("read_file", path="f")]})
    journal.checkpoint("r", messages, 1)
    journal.append("r", "result", dict(agent_id="lead", tool_use_id="id", content="data",
                                       is_error=False, unknown=False))
    end, full = journal.restore(seq, messages[:1])
    assert full[-1]["content"][0]["content"] == "data"
    assert journal.restore() == (end, full)
    journal.sync(full, "next")
    assert journal.latest() == end


def test_two_workspaces_bind_handlers_and_provider(tmp_path):
    pairs = []
    for name in ["alpha", "beta"]:
        root = tmp_path / name
        root.mkdir()
        (root / "file").write_text(name)
        mem = MemoryManager(root)
        mem.store_fact("repo", "name", name)
        pairs.append((base.create_handlers(config=NS(workdir=root)),
                      memory.create_handlers(memory=mem), MemoryProvider(mem)))
    for name, (files, facts, provider) in zip(["alpha", "beta"], pairs):
        assert files["read_file"](path="file") == name
        assert name in facts["memory_recall"](category="repo", key="name")
        assert provider("@memory(repo,name)")[0]["value"] == name
        assert not provider("unrelated")


def test_parallel_order_barriers():
    barrier = threading.Barrier(2)
    finished = []
    def invoke(block):
        if block.id in {"1", "2"}:
            barrier.wait(timeout=2)
            if block.id == "1":
                time.sleep(.02)
        finished.append(block.id)
        return block.id
    blocks = [call("read_file", "1"), call("read_file", "2"),
              call("write_file", "3"), call("read_file", "4")]
    assert list(ordered_batch(blocks, invoke, 4)) == ["1", "2", "3", "4"]
    assert finished == ["2", "1", "3", "4"]


def test_offload_then_recover_original_view(tmp_path):
    (tmp_path / "big").write_text("abc\n"*3000+"last")
    tools = [*base.BASE_TOOLS, ARTIFACT_TOOL]
    agent, _, script = setup_agent(tmp_path, [call("read_file", path="big")], "done", tools=tools)
    history = execute(agent)
    item = json.loads(history[2]["content"][0]["content"])
    assert item["artifact_id"] in str(script.requests[-1])
    agent2, _, _ = setup_agent(tmp_path, [call("read_artifact", artifact_id=item["artifact_id"],
                                              start=3001)], "done", tools=tools)
    restored = RuntimeStore(tmp_path, agent.session_id).restore()[1]
    history = execute(agent2, restored+[user("continue")], session_id=agent.session_id)
    assert history[-2]["content"][0]["content"] == "last"


def test_deduplicate_only_successful_identical_evidence(tmp_path):
    from components.compactor import deduplicate_reads
    h = []
    for i, data in enumerate(["x", "y", "x", "x"]):
        h.append({"role": "assistant", "content": [call("read_file", str(i), path="file")]})
        h.append(user([dict(type="tool_result", tool_use_id=str(i), content=data*900, is_error=i == 3)]))
    view = deduplicate_reads(h)
    assert "result 2" in view[1]["content"][0]["content"]
    assert view[2:] == h[2:]
    assert h[1]["content"][0]["content"] == "x"*900
    assert deduplicate_reads(view) == view


def test_pressure_from_tool_definitions_alone_and_summary_switch(tmp_path):
    definitions = [dict(base.BASE_TOOLS[0], description="x"*24000)]
    agent, events, script = setup_agent(tmp_path, "unused", tools=definitions, context_window=4000,
                                         auto_compaction=False)
    execute(agent)
    assert agent.last_context["tool_tokens"] > agent.context_window
    assert not script.requests
    assert events[-1]["stop_reason"] == "context_window"
    assert not any(e["type"] == "compaction_finished" for e in events)


def test_commit_result_and_intent_are_atomic(tmp_path):
    journal = RuntimeStore(tmp_path, "s")
    assert journal.begin("r", "call", "signature")
    result = {"call_id": "call", "is_error": False}
    journal.commit_result("r", result, settle=True)
    with pytest.raises(ValueError):
        journal.commit_result("r", result, settle=True)
    with journal.connection() as db:
        assert db.execute("SELECT kind FROM events ORDER BY seq").fetchall() == [
            ("intent",), ("result",), ("settled",)]
    assert journal.pending() == []


def test_stale_writer_stops_before_handler(tmp_path):
    journal = RuntimeStore(tmp_path, "s")
    journal.checkpoint("r", [user("first")], 0)
    with pytest.raises(ValueError):
        journal.checkpoint("r2", [user("second")], 0)
    agent, events, script = setup_agent(tmp_path, [call("write_file", path="a", content="oops")])
    execute(agent, session_id="s")
    assert not script.requests and not (tmp_path / "a").exists()
    assert events[-1]["outcome"] == "failed"


def test_write_persistence_failure_fails_closed(tmp_path, monkeypatch):
    def unavailable(*_):
        raise OSError("disk full")
    monkeypatch.setattr(RuntimeStore, "begin", unavailable)
    agent, events, _ = setup_agent(tmp_path, [call("write_file", path="x", content="data")])
    execute(agent)
    assert events[-1]["outcome"] == "failed"
    assert not (tmp_path / "x").exists()


def test_cancel_after_approval_does_not_dispatch(tmp_path):
    token = CancellationToken()
    def cancel(*_):
        token.cancel()
        return True
    handlers = {"write_file": lambda **kw: pytest.fail("cancelled call executed")}
    step = ToolStep(base.BASE_TOOLS, handlers)
    executor = ToolExecutor(run="r", emit=lambda e: None, token=token, deadline=time.monotonic()+10,
                            limit=2, approve=cancel, store=RuntimeStore(tmp_path, "s"))
    result = executor.execute(step, call("write_file", path="x", content="data"))
    assert result.cancelled and not executor.store.pending()


def test_real_write_barrier_and_ordered_tool_results(tmp_path):
    (tmp_path / "f").write_text("old")
    agent, _, _ = setup_agent(tmp_path, [call("read_file", "1", path="f"),
                                         call("read_file", "2", path="f"),
                                         call("write_file", "3", path="f", content="new"),
                                         call("read_file", "4", path="f")], "done", read_workers=4)
    history = execute(agent)
    outputs = history[2]["content"]
    assert [p["tool_use_id"] for p in outputs] == ["1", "2", "3", "4"]
    assert [p["content"] for p in outputs if p["tool_use_id"] != "3"] == ["old", "old", "new"]
    assert (tmp_path / "f").read_text() == "new"


def test_notification_arrives_between_reads(tmp_path):
    sent = threading.Event()
    inbox = []
    def read(path, **kw):
        if path == "slow":
            assert sent.wait(timeout=3)
        return path
    agent, events, script = setup_agent(tmp_path, [call("read_file", "1", path="slow"),
                                                  call("read_file", "2", path="fast")], "done",
                                         read_workers=2, handlers={"read_file": read})
    def on_event(event):
        events.append(event)
        if event["type"] == "tool_resolved" and event["tool_use_id"] == "2":
            inbox.append("arrived")
            sent.set()
    agent.event_callback = on_event
    agent.bus.read_inbox = lambda _: [inbox.pop()] if inbox else []
    execute(agent)
    messages = script.requests[1]["messages"]
    assert [e["tool_use_id"] for e in events if e["type"] == "tool_resolved"] == ["2", "1"]
    assert [p["tool_use_id"] for p in messages[2]["content"]] == ["1", "2"]
    assert "arrived" in str(messages[3])


def test_expired_artifact_not_retrievable(tmp_path, monkeypatch):
    store = RuntimeStore(tmp_path, "s")
    ref = store.save_artifact("op", "value")["artifact_id"]
    monkeypatch.setattr("components.runtime_store.time.time", lambda: 1e12)
    assert store.read_artifact(ref).is_error
    RuntimeStore(tmp_path, "s")
    assert not (store.root / ref).exists()


def test_web_recovery_when_new_question_saved_before_crash(tmp_path):
    web = SessionStore(tmp_path / ".agent" / "sessions")
    first = user("inspect")
    record = web.create(workdir=str(tmp_path), history=[first])
    journal = RuntimeStore(tmp_path, record["id"])
    record["journal_seq"] = journal.checkpoint("a", [first], 0)
    record["history"].append(user("continue"))
    web.save(record)
    extended = record["history"] + [{"role": "assistant", "content": "recovered"}]
    journal.checkpoint("b", extended, 1)
    restored = SessionStore(web.directory).get(record["id"])
    assert restored["history"] == extended and restored["journal_seq"] == journal.latest()


def test_reading_failure_text_is_a_successful_read(tmp_path):
    (tmp_path / "log").write_text("Error: test failed")
    agent, events, _ = setup_agent(tmp_path, [call("read_file", path="log")], "done")
    execute(agent)
    assert [e["status"] for e in events if e["type"] == "tool_resolved"] == ["success"]
