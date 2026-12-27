import uuid

import pytest

from components.evolution import Evolution
from components.memory_manager import MemoryManager
from components.skill_loader import SkillLoader
from test_runtime_integration import setup_agent, call, user


@pytest.fixture
def engine(tmp_path):
    return Evolution(MemoryManager(tmp_path))


def record(engine, reason="verification_passed", tokens=100, path=("grep", "read_file"),
           pressure=False, trial=None, run_id=None):
    trial = trial or engine.begin("修复异常")
    trial.steps.extend(path)
    trial.pressure = pressure
    return engine.finish(trial, run_id or uuid.uuid4().hex, reason, tokens, False)


def test_memory_skill_live_and_isolated(tmp_path, engine):
    loader = SkillLoader(tmp_path / "skills")
    loader.evolution = engine
    record(engine, "verification_failed")
    record(engine, run_id="unique")
    assert record(engine, run_id="unique") is None
    assert "Unknown" in loader.load("learned-repair")
    record(engine)
    file = engine.root / "learned-repair/SKILL.md"
    assert "2 verified" in file.read_text()
    assert "1. grep" in loader.load("learned-repair")
    record(engine)
    assert "3 verified" in file.read_text()
    facts = Evolution(MemoryManager(tmp_path)).begin("fix login").facts
    assert [f["source"] for f in facts] == ["experience", "experience", "learned_skill"]
    assert not engine.begin("add login").facts
    assert not Evolution(MemoryManager(tmp_path / "other")).begin("fix login").facts
    assert len(MemoryManager(tmp_path).query_similar_experiences("repair")) == 4
    for _ in range(12):
        record(engine, "plan_blocked")
    assert not file.exists()
    assert "Unknown" in loader.load("learned-repair")


@pytest.mark.parametrize("reason", ["end_turn", "awaiting_plan_approval", "user_interrupt",
                                    "persistence_error", "operation_denied_or_unconfirmed"])
def test_ungraded_ignored(engine, reason):
    assert record(engine, reason) is None
    assert not engine.begin("fix").facts


def test_challenger_cost_promotion_then_rollback(engine):
    for _ in range(3):
        record(engine, pressure=True)
    assert engine.begin("fix").policy == "compact"
    for _ in range(3):
        result = record(engine, tokens=85)
    assert result["winner"] == "compact"
    assert engine.begin("fix").epoch == 1
    for _ in range(3):
        record(engine, "verification_failed")
    for _ in range(3):
        result = record(engine, tokens=200)
    assert result["winner"] == "default"
    assert engine.begin("fix").policy == "default"


def test_stale_and_inferior_trials(engine):
    stale = engine.begin("fix")
    for _ in range(3):
        record(engine)
    record(engine, trial=stale)
    assert engine.begin("fix").policy == "search"
    for _ in range(3):
        result = record(engine, "verification_failed", tokens=1)
    assert result["winner"] == "default"
    record(engine, trial=stale)
    assert engine.begin("fix").epoch == 1


def test_route_plan_only_when_enabled(tmp_path, engine):
    for _ in range(3):
        record(engine, "verification_failed")
    assert engine.begin("fix").policy == "plan"
    assert Evolution(MemoryManager(tmp_path), planning=False).begin("fix").policy == "search"
    agent, events, _ = setup_agent(tmp_path, "done", "done", evolution=engine, adaptive_planning=True)
    agent.run([user("fix issue")])
    assert next(e for e in events if e["type"] == "task_routed")["route"] == "plan"


def test_live_verified_run_and_recall(tmp_path, engine):
    (tmp_path / "a").write_text("ok")
    for _ in range(3):
        agent, events, _ = setup_agent(tmp_path, [call("read_file", path="a")], "done",
                                       evolution=engine, verification_command="exit 0")
        agent.run([user("fix private-needle")])
        assert events[-1]["stop_reason"] == "verification_passed"
        assert any(e["type"] == "evolution_recorded" for e in events)
    agent, events, script = setup_agent(tmp_path, "done", evolution=engine)
    agent.run([user("fix another")])
    req = script.requests[0]
    assert req["tools"][0]["name"] == "lookup_symbol"
    assert "learned-repair" in str(req["messages"])
    assert "private-needle" not in str(req["messages"])
    assert not any(e["type"] == "evolution_recorded" for e in events)


def test_preview_does_not_train(tmp_path, engine):
    record(engine)
    agent, events, script = setup_agent(tmp_path, "done", evolution=engine)
    agent.run([user("fix it")], plan_mode=True)
    assert "experience" not in str(script.requests[0]["messages"])
    assert not any(e["type"].startswith("evolution") for e in events)


def test_resumed_plan_adds_evidence_without_changing_policy(tmp_path, engine):
    from test_planning import node, submit, delivery, verdict
    (tmp_path / "a").write_text("ok")
    agent, events, _ = setup_agent(tmp_path, submit(node()), delivery(), verdict(),
                                   adaptive_planning=True, evolution=engine)
    history = [user("fix issue")]
    agent.run(history, plan_mode=True)
    assert not engine.begin("fix").facts
    agent.run(history + [user("approved")], resume_plan=agent.current_plan)
    assert events[-1]["stop_reason"] == "plan_verified"
    assert engine.begin("fix").facts[0]["result"] == "plan_verified"
    assert engine.begin("fix").policy == "default"


def test_compact_policy_only_changes_projection(tmp_path, engine):
    for _ in range(3):
        record(engine, pressure=True)
    for i in range(3):
        (tmp_path / str(i)).write_text(str(i) * 1800)
    agent, events, script = setup_agent(tmp_path,
        [call("read_file", str(i), path=str(i)) for i in range(3)], "done", evolution=engine)
    history = [user("fix issue")]
    agent.run(history)
    assert "omitted" in str(script.requests[-1]["messages"])
    assert "omitted" not in str(history)


def test_success_without_checks_and_storage_failure_do_not_change_outcome(tmp_path, engine):
    agent, events, _ = setup_agent(tmp_path, "done", evolution=engine)
    engine.db = tmp_path / "missing" / "db"
    agent.run([user("fix issue")])
    assert events[-1]["stop_reason"] == "end_turn"
    assert any(e["type"] == "evolution_error" for e in events)


def test_fast_cli_restart_reuses_learning(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from components.config import Config
    from core.bootstrap import create_agent
    from test_runtime_integration import Script
    from tools import base

    monkeypatch.setattr(base, "_workdir", tmp_path)
    monkeypatch.setenv("AGENT_EVOLUTION", "1")
    monkeypatch.setenv("AGENT_VERIFY_COMMAND", "exit 0")
    (tmp_path / "a").write_text("ok")
    for _ in range(2):
        client = SimpleNamespace(messages=Script([call("read_file", path="a")], "done"))
        app = create_agent(Config(workdir=tmp_path), client)
        app.agent.run([user("fix smoke test")])
    assert app.agent.evolution.load("learned-repair")
