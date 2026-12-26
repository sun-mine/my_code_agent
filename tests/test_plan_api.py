"""A client can refer to a server revision but cannot supply executable steps."""
import api_server
from api.session_helpers import _session_snapshot
from test_planning import delivery, edit, node, submit, verdict
from test_runtime_integration import setup_agent
from test_session_isolation import data, isolated_server, wait_for


def test_s01_s05_session_bound_version_idempotence_and_restore(isolated_server, monkeypatch):
    env = isolated_server
    sid = env["first"]["id"]
    root = env["workspace"]
    other = env["store"].create(workdir=str(root), mode="auto")
    agent, _, script = setup_agent(root, submit(node(write=True)), delivery(edit("", "ok")),
                                   verdict(), adaptive_planning=True)
    monkeypatch.setattr(api_server, "agent_instance", agent)
    client = api_server.app.test_client()
    chat = client.post("/api/chat", json={"session_id": sid, "message": "implement", "mode": "plan"})
    assert chat.status_code == 200
    wait_for(lambda: api_server._running_ctx is None)
    plan = _session_snapshot(sid)["plan"]
    assert plan["status"] == "pending" and not (root / "a").exists()
    assert _session_snapshot(other["id"])["plan"] is None
    request = {k: plan[k] for k in ("plan_id", "revision", "plan_hash")}
    request.update(session_id=sid, request_id="approve")
    def approve(**changes):
        return client.post("/api/plan/execute", json={**request, **changes})
    assert approve(revision=2).status_code == 409
    assert approve(plan_hash="stale").status_code == 409
    assert approve(session_id=other["id"]).status_code == 409
    assert approve(request_id=None).status_code == 400
    result = data(approve(plan_content="write another file"))
    assert data(approve())["run_id"] == result["run_id"]
    wait_for(lambda: api_server._running_ctx is None)
    assert data(approve())["run_id"] == result["run_id"]
    assert approve(request_id="another").status_code == 409
    assert _session_snapshot(sid)["plan"]["status"] == "completed"
    assert len(script.requests) == 3 and (root / "a").read_text() == "ok"
