"""Exercise the shared session through the real DAG and scripted model turns."""
import json

import pytest

from core.worker import WORKER_ROUNDS
from test_planning import delivery, edit, node, run, submit, verdict
from test_runtime_integration import call


def test_worker_pages_snapshot_and_coordinator_publishes(tmp_path):
    prefix = "x" * 25000
    path = tmp_path / "a"
    path.write_text(prefix + "Error: old")
    agent, events, script, _ = run(
        tmp_path, submit(node(write=True)),
        [call("grep", "find", path="a", pattern="Error:")],
        [call("read_file", "page", path="a", offset=len(prefix))],
        delivery(edit("old", "ok")), verdict())
    assert agent.current_plan["status"] == "completed"
    assert agent.current_plan["attempts"] == {"A": 1}
    first, second, third = script.requests[1:4]
    assert json.loads(first["messages"][0]["content"])["inputs"]["a"]["paged"]
    assert {t["name"] for t in first["tools"]} == {"deliver_node", "read_file", "grep"}
    assert second["messages"][-1]["content"][0]["content"] == "[25000]"
    assert third["messages"][-1]["content"][0]["content"] == "Error: old"
    starts = [e for e in events if e["type"] == "tool_start"]
    assert [(e["name"], e["agent_id"]) for e in starts if e["purpose"] == "worker"] == [
        ("grep", "plan-A"), ("read_file", "plan-A")]
    assert [e["purpose"] for e in starts if e["name"] == "write_file"] == ["plan"]
    assert path.read_text() == prefix + "Error: ok"


@pytest.mark.parametrize("response", [
    [call("read_file", path="b")],
    [call("grep", path="../b", pattern="secret")],
    [call("write_file", path="a", content="bad")],
    [call("bash", command="exit 0")],
    [call("task", prompt="inspect")],
    delivery(edit("old", "ok")) + [call("read_file", "other", path="a")],
    [call("deliver_node", outcome="ready")],
    "done",
])
def test_worker_rejects_escape_or_invalid_delivery(tmp_path, response):
    (tmp_path / "a").write_text("old")
    (tmp_path / "b").write_text("secret")
    agent, events, script, _ = run(tmp_path, submit(node(write=True)), response,
                                   delivery(edit("old", "ok")), verdict())
    assert agent.current_plan["status"] == "blocked"
    assert len(script.requests) == 2
    assert (tmp_path / "a").read_text() == "old"
    assert not any(e["type"] == "tool_start" and e["purpose"] == "worker" for e in events)


def test_worker_round_limit_stops_without_publish(tmp_path):
    (tmp_path / "a").write_text("old")
    reads = [[call("read_file", str(i), path="a")] for i in range(WORKER_ROUNDS)]
    agent, _, script, _ = run(tmp_path, submit(node(write=True)), *reads,
                              delivery(edit("old", "ok")), verdict())
    assert agent.current_plan["status"] == "blocked"
    assert "轮上限" in agent.current_plan["reason"]
    assert len(script.requests) == WORKER_ROUNDS + 1
    assert (tmp_path / "a").read_text() == "old"
