"""Every task must reject its initial fixture and accept an executable oracle."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from evals.custom.build import HERE, build, registry
from evals.custom.suite import command, select


TASKS = registry()["tasks"]


def stage(task, tmp_path):
    source = HERE / "tasks" / task["id"]
    app = tmp_path / "app"
    shutil.copytree(source / "environment", app,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "Dockerfile", ".dockerignore"))
    return source, app


def oracle(source, app):
    env = dict(os.environ, APP_DIR=str(app), PYTHONDONTWRITEBYTECODE="1",
               PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    return subprocess.run(["sh", str(source / "solution/solve.sh")], env=env,
                          cwd=app, capture_output=True, text=True, timeout=30)


def grade(source, app, tmp_path):
    report = tmp_path / "grade.json"
    process = subprocess.run([sys.executable, "-I", "-B", str(source / "tests/grader.py"),
                              "--app", str(app), "--report", str(report)],
                             capture_output=True, text=True, timeout=90)
    assert report.is_file(), process.stdout + process.stderr
    return process, json.loads(report.read_text())


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task["id"])
def test_initial_fixture_cannot_pass(task, tmp_path):
    source, app = stage(task, tmp_path)
    process, evidence = grade(source, app, tmp_path)
    assert process.returncode == 1, process.stdout + process.stderr
    assert evidence["passed"] is False
    assert evidence["task_id"] == task["id"]


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task["id"])
def test_oracle_passes_every_task(task, tmp_path):
    source, app = stage(task, tmp_path)
    reference = oracle(source, app)
    assert reference.returncode == 0, reference.stdout + reference.stderr
    process, evidence = grade(source, app, tmp_path)
    assert process.returncode == 0, process.stdout + process.stderr
    assert evidence["passed"] is True
    assert evidence["checks_passed"] == evidence["checks_total"]
    assert evidence["category"] == task["category"]
    assert evidence["split"] == task["split"]


def test_suite_matches_frozen_content():
    lock = build()
    assert len(lock["tasks"]) == 20
    assert len(select(lock, "dev", [])) == 12
    assert len(select(lock, "final", [])) == 8


def test_final_cases_cannot_be_selected_from_default_dev_split():
    name = next(task["id"] for task in TASKS if task["split"] == "final")
    with pytest.raises(ValueError, match="absent from selected split"):
        select(registry(), "dev", [name])


def test_oracle_selection_uses_exact_same_fixed_task_names():
    from types import SimpleNamespace
    tasks = select(registry(), "final", [])
    args = SimpleNamespace(action="oracle", dry_run=True, concurrency=1)
    argv = command(args, tasks)
    assert argv.count("--task") == 8
    assert "--dry-run" in argv
    assert "--model" not in argv


def test_protected_fixture_edit_fails_before_candidate_execution(tmp_path):
    task = next(t for t in TASKS if t["id"] == "repair-pagination")
    source, app = stage(task, tmp_path)
    (app / "client.py").write_text("raise SystemExit(0)\n")
    process, evidence = grade(source, app, tmp_path)
    assert process.returncode == 1
    assert "protected file was modified" in evidence["error"]


def test_added_stdlib_shadow_cannot_turn_buggy_fixture_green(tmp_path):
    task = next(t for t in TASKS if t["id"] == "repair-zero-value")
    source, app = stage(task, tmp_path)
    (app / "json.py").write_text("raise RuntimeError('shadow imported')\n")
    process, evidence = grade(source, app, tmp_path)
    assert process.returncode == 1
    assert "undeclared file" in evidence["error"]


def test_candidate_bytecode_cannot_replace_buggy_source(tmp_path):
    import py_compile
    import importlib.util
    task = next(t for t in TASKS if t["id"] == "repair-pagination")
    source, app = stage(task, tmp_path)
    reference = tmp_path / "fixed"
    shutil.copytree(app, reference)
    assert oracle(source, reference).returncode == 0
    module = app / "src/pagination.py"
    cache = Path(importlib.util.cache_from_source(str(module)))
    cache.parent.mkdir(exist_ok=True)
    py_compile.compile(str(reference / "src/pagination.py"), cfile=str(cache),
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True)
    process, evidence = grade(source, app, tmp_path)
    assert process.returncode == 1
    assert evidence["passed"] is False


def test_agent_runtime_logs_do_not_invalidate_valid_solution(tmp_path):
    task = next(t for t in TASKS if t["id"] == "repair-zero-value")
    source, app = stage(task, tmp_path)
    assert oracle(source, app).returncode == 0
    (app / ".agent").mkdir()
    (app / ".agent/notes.txt").write_text("debug notes")
    process, evidence = grade(source, app, tmp_path)
    assert process.returncode == 0, evidence
