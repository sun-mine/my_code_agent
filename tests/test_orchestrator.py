"""Dependency, isolation and verification gates with scripted model responses."""
import json
import threading

import pytest

from core.run_policy import RunLimits
from test_runtime_integration import Script, execute, setup_agent, user
from test_planning import delivery, edit, node, run, submit, verdict


@pytest.mark.parametrize("wait_for_a", [True, False])
def test_p02_p03_ready_dependency_not_global_barrier(tmp_path, wait_for_a):
    (tmp_path / "a").write_text("ok")
    barrier = threading.Barrier(2, timeout=4)
    release = threading.Event()
    a, events, script = setup_agent(tmp_path, adaptive_planning=True)
    plan = submit(node(), node("B"), node("C", needs=["A", "B"] if wait_for_a else ["B"]))
    def respond(**request):
        tool = request["tools"][0]["name"]
        response = plan
        if tool == "deliver_node":
            key = json.loads(request["messages"][0]["content"])["node"]["node_id"]
            if key in ("A", "B"):
                barrier.wait()
            if key == "A":
                assert release.wait(4)
            response = delivery()
        elif tool == "review_result":
            response = verdict()
        return Script(response).stream(**request)
    def observe(event):
        events.append(event)
        if (event["type"], event.get("node_id")) == (
                ("node_verified", "B") if wait_for_a else ("node_started", "C")):
            release.set()
    a.event_callback = observe
    script.stream = respond
    execute(a, [user("并行执行")])
    order = [(e["type"], e.get("node_id")) for e in events]
    assert a.current_plan["status"] == "completed"
    c = order.index(("node_started", "C"))
    assert order.index(("node_verified", "B")) < c
    assert (order.index(("node_verified", "A")) < c) == wait_for_a


def test_p04_shared_file_serialized_and_user_content_preserved(tmp_path):
    p = tmp_path / "a"
    p.write_text("user old text")
    a, events, _, _ = run(tmp_path, submit(node(write=True), node("B", write=True, expected="done")),
        delivery(edit("old", "ok")), delivery(edit("text", "done")), verdict(), parallel_writes=True)
    assert p.read_text() == "user ok done"
    assert a.current_plan["status"] == "completed"
    assert [e["type"] for e in events if e["type"].startswith("node_")] == ["node_started", "node_verified"] * 2


def test_p04_change_during_approval(tmp_path):
    p = tmp_path / "a"
    p.write_text("old")
    def approve(_, name, args):
        if name == "write_file":
            p.write_text("user changes")
        return True
    a, _, _, _ = run(tmp_path, submit(node(write=True)), delivery(edit("old", "ok")), approval_callback=approve)
    assert p.read_text() == "user changes" and a.current_plan["status"] == "blocked"


@pytest.mark.parametrize("node_check", [True, False])
def test_v01_v04_failed_required_verification(tmp_path, node_check):
    (tmp_path / "a").write_text("ok")
    first = node()
    if node_check:
        first["checks"].append({"kind": "test", "expected": "required"})
    steps = [delivery()] if not node_check else []
    a, events, _, _ = run(tmp_path, submit(first, node("B", needs=["A"])), delivery(), *steps,
        verification_command="exit 1", limits=RunLimits(max_repair_attempts=0), max_replans=0)
    assert a.current_plan["status"] == "blocked"
    assert ("B" in a.current_plan["attempts"]) != node_check
    assert any(e["type"] == "verification" and e["state"] == "failed" for e in events)
    assert events[-1]["outcome"] == "incomplete"


def test_v02_local_repair_rechecks_without_revision(tmp_path):
    a, events, script, _ = run(tmp_path, submit(node(write=True)),
        delivery(edit("", "wrong")), delivery(edit("", "ok")), verdict())
    assert a.current_plan["status"] == "completed" and a.current_plan["revision"] == 1
    assert [e["verdict"] for e in events if e["type"] == "node_verified"] == ["repair", "pass"]
    assert json.loads(script.requests[2]["messages"][0]["content"])["feedback"]["checks"]
    assert sum(e.get("name") == "write_file" and e["type"] == "tool_start" for e in events) == 1


def test_v03_revise_preserves_unaffected_branch(tmp_path):
    (tmp_path / "a").write_text("ok")
    first, second = node(), node("B", needs=["A"])
    a, _, _, _ = run(tmp_path, submit(first, second), delivery(), delivery(outcome="replan"),
        submit(first, dict(second, goal="use actual interface")), delivery(), verdict())
    assert a.current_plan["attempts"] == {"A": 1, "B": 2}
    assert a.current_plan["revision"] == 2 and a.current_plan["status"] == "completed"


def test_v05_refuse_weaker_revision_and_repeated_failure(tmp_path):
    (tmp_path / "a").write_text("wrong")
    a, _, _, _ = run(tmp_path, submit(node()), delivery(outcome="replan"), submit(node(expected="wrong")))
    assert a.current_plan["status"] == "blocked" and "验收" in a.current_plan["reason"]
    a, _, _, _ = run(tmp_path, submit(node()), delivery(), delivery())
    assert a.current_plan["status"] == "blocked" and "相同失败" in a.current_plan["reason"]


def test_v01_behavior_needs_independent_review(tmp_path):
    (tmp_path / "a").write_text("ok")
    first = dict(node(), checks=[dict(kind="behavior", expected="actual result")])
    a, _, _, _ = run(tmp_path, submit(first, node("B", needs=["A"])), delivery(), verdict("blocked"))
    assert a.current_plan["status"] == "blocked" and "B" not in a.current_plan["attempts"]


def test_disjoint_writers_stage_concurrently_and_publish_in_order(tmp_path):
    barrier = threading.Barrier(2, timeout=4)
    a, events, script = setup_agent(tmp_path, adaptive_planning=True, parallel_writes=True)
    initial = submit(node(write=True), node("B", "b", write=True))

    def respond(**request):
        response = initial
        if request["tools"][0]["name"] == "deliver_node":
            payload = json.loads(request["messages"][0]["content"])
            path, = payload["node"]["write_set"]
            assert payload["inputs"] == {path: None}
            barrier.wait()
            response = delivery(edit("", "ok", path))
        elif request["tools"][0]["name"] == "review_result":
            response = verdict()
        return Script(response).stream(**request)

    script.stream = respond
    execute(a, [user("并行执行")])
    assert a.current_plan["status"] == "completed"
    assert [e["node_id"] for e in events if e["type"] == "node_verified"] == ["A", "B"]
    assert (tmp_path / "a").read_bytes() == (tmp_path / "b").read_bytes() == b"ok"


def test_worker_cannot_publish_outside_scope(tmp_path):
    a, _, _, _ = run(tmp_path, submit(node(write=True)), delivery(edit("", "ok", "b")))
    assert a.current_plan["status"] == "blocked"
    assert not (tmp_path / "b").exists()


def test_final_check_does_not_waive_previous_write_requirement(tmp_path):
    a, _, _, _ = run(tmp_path, submit(node(write=True), node("B", write=True, expected="new")),
                     delivery(edit("", "ok")), delivery(edit("ok", "new")), max_replans=0)
    assert a.current_plan["status"] == "blocked" and "A" not in a.current_plan["done"]


def test_verification_command_is_not_an_arbitrary_model_command(tmp_path):
    (tmp_path / "a").write_bytes(b"ok")
    a, _, _, _ = run(tmp_path, submit(node()), delivery(), verdict(), verification_command="exit 0")
    assert a.current_plan["status"] == "completed"
