import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from components.command_runner import CancellationToken
from components.runtime_store import RuntimeStore
from core.orchestrator import DELIVER, Requests
from core.tool_runtime import ToolExecutor
from core.verification import Blocked
from test_planning import delivery, edit, node, run, submit, verdict
from test_runtime_integration import Script, execute, setup_agent, user


def test_s01_s05_interrupt_drops_pending_edit(tmp_path):
    a, events, script = setup_agent(tmp_path, adaptive_planning=True)
    def respond(**request):
        if request["tools"][0]["name"] == "deliver_node":
            a.interrupt()
            return Script(delivery(edit("", "ok"))).stream(**request)
        return Script(submit(node(write=True), node("B", needs=["A"]))).stream(**request)
    script.stream = respond
    execute(a, [user("并行执行")])
    state = RuntimeStore(tmp_path, a.session_id).latest_plan()
    assert state["status"] == "blocked" and not state["running"]
    assert state["attempts"] == {"A": 1} and not (tmp_path / "a").exists()
    assert any(e["type"] == "interrupted" for e in events)


def test_s02_concurrent_reservations(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    def respond(*args, **kwargs):
        entered.set()
        assert release.wait(4)
        return type("Response", (), {"content": delivery(), "usage": None})()
    monkeypatch.setattr("core.orchestrator._request", respond)
    charges = []
    executor = ToolExecutor(run="r", emit=lambda e: None, token=CancellationToken(),
        deadline=time.monotonic() + 10, limit=1, remaining=lambda: 3000,
        on_usage=lambda usage, purpose: charges.append(usage))
    requests = Requests(None, "fake", executor, 4)
    with ThreadPoolExecutor(2) as pool:
        task = pool.submit(requests.ask, "worker", {}, DELIVER)
        assert entered.wait(4)
        try:
            with pytest.raises(Blocked, match="额度"):
                requests.ask("worker", {}, DELIVER)
        finally:
            release.set()
        assert task.result()["outcome"] == "ready"
    assert requests.reserved == 0 and len(charges) == 1


def test_s03_pending_intent_after_crash_blocks_redispatch(tmp_path):
    a, _, script, history = run(tmp_path, submit(node(write=True)), message="只给计划")
    store = RuntimeStore(tmp_path, a.session_id)
    store.begin("old", "op", "sig")
    (tmp_path / "a").write_text("unconfirmed")
    execute(a, history + [user("继续")], resume_plan=store.latest_plan())
    assert store.latest_plan()["status"] == "blocked" and store.pending() == ["op"]
    assert len(script.requests) == 1 and (tmp_path / "a").read_text() == "unconfirmed"


def test_s04_restart_rechecks_inputs_and_descendants(tmp_path):
    for name in ["a", "b"]:
        (tmp_path / name).write_text("ok")
    a, _, _, _ = run(tmp_path, submit(node(), node("B", "b"), node("C", "b", needs=["A"])),
                      delivery(), delivery(), delivery(), verdict("blocked"), plan_workers=1)
    store = RuntimeStore(tmp_path, a.session_id)
    state = store.latest_plan()
    assert len(state["done"]) == 3
    (tmp_path / "a").write_text("ok modified")
    b, events, _ = setup_agent(tmp_path, delivery(), delivery(), verdict(), adaptive_planning=True)
    b.session_id = a.session_id
    _, history = store.restore()
    execute(b, history + [user("继续")], resume_plan=state)
    assert store.latest_plan()["status"] == "completed"
    assert [e["node_id"] for e in events if e["type"] == "node_invalidated"] == ["A", "C"]
    assert b.current_plan["attempts"] == {"A": 2, "B": 1, "C": 2}
    assert b.current_plan["costs"]["tokens"] > 0


def test_revised_preview_waits_for_fresh_approval(tmp_path):
    first = node(write=True)
    a, _, script, history = run(tmp_path, submit(first), delivery(outcome="replan"),
        submit(dict(first, goal="implement workaround")), delivery(edit("", "ok")), verdict(),
        message="只给我计划")
    store = RuntimeStore(tmp_path, a.session_id)
    execute(a, history, resume_plan=store.latest_plan())
    state = store.latest_plan()
    assert state["revision"] == 2 and state["status"] == "pending"
    assert len(script.requests) == 3 and not (tmp_path / "a").exists()
    execute(a, history, resume_plan=state)
    assert store.latest_plan()["status"] == "completed"


def test_unrelated_request_invalidates_old_plan(tmp_path):
    a, _, _, history = run(tmp_path, submit(node()), "a different answer", message="只给计划")
    store = RuntimeStore(tmp_path, a.session_id)
    assert store.latest_plan()["status"] == "pending"
    execute(a, history + [user("你好")])
    assert store.latest_plan() is None
