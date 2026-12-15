import json

from evals.custom._grader import grade
from evals.terminal_bench.analyze import report


def test_hidden_checks_cannot_count_as_agent_recovery(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "client.py").write_text(
        "import json,pathlib\n"
        "p=pathlib.Path('.recovery'); p.mkdir(exist_ok=True)\n"
        "(p/'events.json').write_text(json.dumps([{'status':'error'},{'status':'ok'}]))\n"
        "print('42')\n"
    )
    spec = {"id": "probe", "category": "recovery", "split": "dev", "kind": "rpc",
            "client": "client.py", "protected_files": {}, "allowed_changes": ["client.py"],
            "recovery_evidence": {"path": ".recovery/events.json", "minimum_events": 2},
            "checks": [{"name": "probe", "input": {}, "expected": 42}]}
    result = grade(app, spec)
    assert result["passed"] is True
    assert result["check_log_error"] is False
    assert result["check_log_error_then_ok"] is False


def test_workspace_check_logs_are_diagnostic_not_agent_recovery_scores(tmp_path):
    for i, (reward, exposed, recovered) in enumerate([(1, True, True), (1, False, True), (0, True, True)]):
        trial = tmp_path / str(i)
        (trial / "verifier").mkdir(parents=True)
        (trial / "result.json").write_text(json.dumps({
            "task_name": f"r{i}", "reward_valid": True,
            "verifier_result": {"rewards": {"reward": reward}},
        }))
        (trial / "verifier/custom-grading.json").write_text(json.dumps({
            "category": "recovery", "split": "dev", "check_log_instrumented": True,
            "check_log_error": exposed, "check_log_error_then_ok": recovered,
        }))
    result = report(tmp_path)
    assert result["diagnostic_check_log_errors"] == 2
    assert "recovery_success_rate" not in result
    assert result["by_category"]["recovery"] == {
        "trials": 3, "pass": 2, "fail": 1, "error": 0, "unscored": 0,
    }


def test_missing_recovery_evidence_has_no_invented_rate(tmp_path):
    (tmp_path / "t").mkdir()
    (tmp_path / "t/result.json").write_text(json.dumps({
        "task_name": "normal", "reward_valid": True,
        "verifier_result": {"rewards": {"reward": 1}},
    }))
    result = report(tmp_path)
    assert result["diagnostic_check_log_errors"] == 0
    assert "recovery_success_rate" not in result
