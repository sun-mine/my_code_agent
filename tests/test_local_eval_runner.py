"""Local task selection and authoritative grader exit status, without a model."""
import json
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals.terminal_bench import runner
from evals.terminal_bench.analyze import trial


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "load_environment", lambda: None)
    monkeypatch.setattr(runner, "doctor", lambda *args, **kwargs: True)
    monkeypatch.setattr(runner, "RESULTS", tmp_path / "results")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_MODEL", "unused")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    task = tmp_path / "my tasks" / "repair-pagination"
    task.mkdir(parents=True)
    (task / "task.toml").write_text('schema_version = "1.4"\n')
    (task / "instruction.md").write_text("Repair the example.\n")
    (task / "environment").mkdir()
    (task / "environment" / "Dockerfile").write_text("FROM python:3.12-slim\n")
    (task / "tests").mkdir()
    (task / "tests" / "test.sh").write_text("#!/bin/sh\nexit 0\n")
    return task


def test_local_dry_run_keeps_local_filters(configured, capsys):
    collection = configured.parent
    assert runner.main(["run", "--path", str(collection), "--task", "repair-*",
                        "--model", "demo", "--dry-run"]) == 0
    command = shlex.split(capsys.readouterr().out)
    assert command[command.index("-p") + 1] == str(collection.resolve())
    assert command[command.index("-i") + 1] == "repair-*"
    assert "-d" not in command
    assert "custom-full" in command[command.index("--job-name") + 1]
    assert "not-a-real-key" not in command


def test_custom_oracle_does_not_use_hello_world(configured, capsys):
    assert runner.main(["oracle", "--path", str(configured), "--dry-run"]) == 0
    command = shlex.split(capsys.readouterr().out)
    assert command[command.index("-p") + 1] == str(configured.resolve())
    assert command[command.index("-a") + 1] == "oracle"
    assert "hello-world/hello-world" not in command


def test_custom_oracle_filters_collection_and_honors_concurrency(configured, capsys):
    assert runner.main(["oracle", "--path", str(configured.parent), "--task", "repair-*",
                        "--concurrency", "2", "--dry-run"]) == 0
    command = shlex.split(capsys.readouterr().out)
    assert command[command.index("-i") + 1] == "repair-*"
    assert command[command.index("-n") + 1] == "2"


def test_oracle_filter_requires_a_local_collection(configured):
    with pytest.raises(SystemExit) as exc:
        runner.main(["oracle", "--task", "repair-*", "--dry-run"])
    assert exc.value.code == 2


def test_invalid_local_path_is_rejected(configured):
    with pytest.raises(SystemExit) as exc:
        runner.main(["run", "--path", str(configured / "missing"), "--dry-run"])
    assert exc.value.code == 2


def test_incomplete_single_task_is_not_reinterpreted_as_a_collection(configured):
    (configured / "instruction.md").unlink()
    with pytest.raises(SystemExit) as exc:
        runner.main(["run", "--path", str(configured), "--dry-run"])
    assert exc.value.code == 2


def test_published_diagnostic_prompt_cannot_leak_into_custom_task(configured):
    with pytest.raises(SystemExit) as exc:
        runner.main(["run", "--path", str(configured), "--diagnostic-checks", "--dry-run"])
    assert exc.value.code == 2


@pytest.mark.parametrize("flags", [["--task", "missing"], ["--limit", "2"]])
def test_single_task_does_not_silently_ignore_selection(configured, flags):
    with pytest.raises(SystemExit) as exc:
        runner.main(["run", "--path", str(configured), "--dry-run", *flags])
    assert exc.value.code == 2


def fake_harbor(monkeypatch, reward, *, error=None):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        job = Path(command[command.index("-o") + 1]) / command[command.index("--job-name") + 1]
        trial = job / "trial"
        trial.mkdir(parents=True)
        result = {"task_name": "repair-pagination", "verifier_result": {"rewards": {"reward": reward}},
                  "reward_valid": True}
        if error:
            result["exception_info"] = {"exception_type": error}
        (trial / "result.json").write_text(json.dumps(result))
        (job / "result.json").write_text(json.dumps({
            "n_total_trials": 1,
            "finished_at": "2026-12-09T04:00:00Z",
            "stats": {"n_completed_trials": 1, "n_errored_trials": 0,
                      "n_running_trials": 0, "n_pending_trials": 0, "n_cancelled_trials": 0},
        }))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("reward,error,expected", [
    (1, None, 0), (0, None, 1), (None, None, 1), (1, "VerifierTimeoutError", 1),
])
def test_harbor_exit_zero_does_not_override_grading(configured, monkeypatch, reward, error, expected):
    fake_harbor(monkeypatch, reward, error=error)
    assert runner.main(["run", "--path", str(configured), "--model", "demo"]) == expected


def test_local_ablation_collects_all_profiles_even_after_failed_grade(configured, monkeypatch):
    calls = fake_harbor(monkeypatch, 0)
    assert runner.main(["run", "--path", str(configured), "--mode", "ablation", "--model", "demo"]) == 1
    assert len(calls) == 4
    assert all("-p" in command for command in calls)
    assert {command[command.index("--ak") + 1] for command in calls} == {
        "profile=bash", "profile=files", "profile=full", "profile=subagent",
    }


def test_missing_trial_cannot_raise_a_partial_run_to_success(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({
        "n_total_trials": 2,
        "finished_at": "2026-12-09T04:00:00Z",
        "stats": {"n_completed_trials": 1, "n_pending_trials": 1},
    }))
    assert not runner.job_passed(tmp_path, {"trials": 1, "passed": 1})


def test_missing_job_metadata_cannot_count_as_success(tmp_path):
    assert not runner.job_passed(tmp_path, {"trials": 1, "passed": 1})


@pytest.mark.parametrize("extra,status", [
    ({"reward_valid": False}, "unscored"),
    ({}, "unscored"),
    ({"reward_valid": True, "step_results": [
        {"exception_info": {"exception_type": "AgentTimeoutError"}}]}, "error"),
])
def test_invalid_or_step_failed_rewards_do_not_pass(tmp_path, extra, status):
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"task_name": "x", "verifier_result": {"rewards": {"reward": 1}}, **extra}))
    assert trial(path)["status"] == status
