"""Routing and plan validation use the real loop and no external credentials."""
import pytest

from components.runtime_store import RuntimeStore
from core.planning import validate
from test_runtime_integration import call, execute, setup_agent, user


def node(key="A", path="a", *, needs=(), write=False, expected="ok"):
    return dict(node_id=key, goal=f"check {path}", depends_on=list(needs),
                read_set=[] if write else [path], write_set=[path] if write else [],
                checks=[dict(kind="contains", path=path, expected=expected)])


def submit(*nodes):
    return [call("submit_plan", nodes=list(nodes))]


def delivery(*edits, outcome="ready", summary="found"):
    return [call("deliver_node", outcome=outcome, summary=summary, edits=list(edits))]


def edit(before, after, path="a"):
    return dict(path=path, old_text=before, new_text=after)


def verdict(value="pass"):
    return [call("review_result", verdict=value, reason="checked")]


def run(root, *steps, message="并行执行任务", **options):
    agent, events, script = setup_agent(root, *steps, adaptive_planning=True, **options)
    history = execute(agent, [user(message)])
    return agent, events, script, history


@pytest.mark.parametrize("nodes", [
    [node(needs=["B"]), node("B", needs=["A"])], [node(needs=["Z"])],
    [node(), node()], [dict(node(), checks=[])], [node(path="../secret")],
    [node(path=".agent/runtime/x")], [node(path=".env")], [node(path="/etc/passwd")],
])
def test_p01_invalid_graph(tmp_path, nodes):
    with pytest.raises(ValueError):
        validate({"nodes": nodes}, tmp_path)


def test_r01_no_extra_model_turn(tmp_path):
    _, events, script, _ = run(tmp_path, "你好", message="你好")
    assert len(script.requests) == 1
    assert not any(e["type"] == "node_started" for e in events)
    a, _, script, _ = run(tmp_path, [call("write_file", path="a", content="ok")],
                          [call("read_file", path="a")], "done", message="修改标题")
    assert (tmp_path / "a").read_text() == "ok"
    assert len(script.requests) == 3 and a.current_plan is None


def test_r02_upgrade_does_not_repeat_write(tmp_path):
    a, events, _, _ = run(tmp_path, [call("write_file", path="a", content="ok")],
                          submit(node()), delivery(), verdict(), message="修改标题")
    assert a.current_plan["status"] == "completed", events[-4:]
    assert sum(e.get("name") == "write_file" and e["type"] == "tool_start" for e in events) == 1


def test_r03_approval_before_write(tmp_path):
    a, events, script, history = run(tmp_path, submit(node(write=True)),
        delivery(edit("", "ok")), verdict(), message="只给我计划，先不要执行")
    store = RuntimeStore(tmp_path, a.session_id)
    state = store.latest_plan()
    assert state["status"] == "pending" and len(script.requests) == 1
    assert not (tmp_path / "a").exists()
    history.append(user("批准"))
    execute(a, history, resume_plan=state)
    assert store.latest_plan()["status"] == "completed", events[-4:]
    assert (tmp_path / "a").read_text() == "ok"


def test_r03_readonly_and_denied_delegation(tmp_path):
    (tmp_path / "a").write_text("ok")
    a, events, _, _ = run(tmp_path, [call("write_file", path="a", content="bad")],
        submit(node(write=True)), submit(node()), delivery(), verdict(), message="只分析，先别改代码")
    assert a.current_plan["readonly"] and a.current_plan["status"] == "completed"
    assert not any(e.get("name") == "write_file" and e["type"] == "tool_start" for e in events)
    a, _, script, _ = run(tmp_path, submit(node(write=True)), approval_callback=lambda _, name, args: name != "task")
    assert a.current_plan["status"] == "blocked" and len(script.requests) == 1
    assert (tmp_path / "a").read_text() == "ok"


def test_mixed_submit_and_write_rejected_as_a_whole(tmp_path):
    proposal = submit(node(write=True))
    a, _, _, _ = run(tmp_path, proposal + [call("write_file", "x", path="a", content="bad")],
                     proposal, message="只给计划")
    assert a.current_plan["status"] == "pending" and not (tmp_path / "a").exists()
    assert a.current_plan["costs"]["calls"] == 3


def test_no_fallback_after_denial(tmp_path):
    asks = []
    _, events, script, _ = run(tmp_path, [call("write_file", path="a", content="bad"),
                                         call("bash", "alternative", command="exit 0")],
                              [call("bash", command="exit 0")], message="改标题",
                              approval_callback=lambda _, name, args: asks.append(name) or False)
    assert asks == ["write_file"]
    assert len(script.requests) == 1 and events[-1]["outcome"] == "incomplete"
    assert not (tmp_path / "a").exists()
