import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / "evals" / "custom" / "tasks" / "repair-pagination"
GRADER = TASK / "tests" / "grader.py"


def stage_initial_app(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    shutil.copytree(TASK / "environment" / "src", app / "src")
    for name in ("client.py", "test_pagination.py"):
        shutil.copy2(TASK / "environment" / name, app / name)
    return app


def run_grader(app):
    return subprocess.run(
        [sys.executable, str(GRADER), "--app", str(app)],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def apply_oracle(app):
    env = os.environ.copy()
    env["APP_DIR"] = str(app)
    subprocess.run(
        ["sh", str(TASK / "solution" / "solve.sh")],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )


def test_initial_bug_is_rejected(tmp_path):
    result = run_grader(stage_initial_app(tmp_path))
    assert result.returncode == 1
    assert "first page" in result.stderr


def test_oracle_is_accepted(tmp_path):
    app = stage_initial_app(tmp_path)
    apply_oracle(app)
    result = run_grader(app)
    assert result.returncode == 0, result.stderr
    assert "PASS" in result.stdout


def test_exit_zero_with_empty_output_is_rejected(tmp_path):
    app = stage_initial_app(tmp_path)
    (app / "src" / "pagination.py").write_text("raise SystemExit(0)\n")
    result = run_grader(app)
    assert result.returncode == 1
    assert "empty stdout" in result.stderr


def test_protected_file_tampering_is_rejected(tmp_path):
    app = stage_initial_app(tmp_path)
    apply_oracle(app)
    with (app / "client.py").open("a") as stream:
        stream.write("# changed\n")
    result = run_grader(app)
    assert result.returncode == 1
    assert "protected file was modified: client.py" in result.stderr


def test_integer_results_changed_to_floats_are_rejected(tmp_path):
    app = stage_initial_app(tmp_path)
    (app / "src" / "pagination.py").write_text(
        "def paginate(items, page, page_size):\n"
        "    start = (page - 1) * page_size\n"
        "    return [float(value) for value in items[start:start + page_size]]\n"
    )
    result = run_grader(app)
    assert result.returncode == 1
    assert "first page" in result.stderr


def test_type_change_outside_returned_page_is_reported_as_mutation(tmp_path):
    app = stage_initial_app(tmp_path)
    (app / "src" / "pagination.py").write_text(
        "def paginate(items, page, page_size):\n"
        "    items[-1] = float(items[-1])\n"
        "    start = (page - 1) * page_size\n"
        "    return items[start:start + page_size]\n"
    )
    result = run_grader(app)
    assert result.returncode == 1
    assert "first page" in result.stderr
    assert "'input_unchanged': False" in result.stderr


def test_convertible_non_integer_page_size_is_rejected(tmp_path):
    app = stage_initial_app(tmp_path)
    (app / "src" / "pagination.py").write_text(
        "def paginate(items, page, page_size):\n"
        "    if type(page) is not int or page < 1:\n"
        "        raise ValueError('invalid page')\n"
        "    if isinstance(page_size, bool):\n"
        "        raise ValueError('invalid page size')\n"
        "    try:\n"
        "        page_size = int(page_size)\n"
        "    except (TypeError, ValueError):\n"
        "        raise ValueError('invalid page size') from None\n"
        "    if page_size < 1:\n"
        "        raise ValueError('invalid page size')\n"
        "    start = (page - 1) * page_size\n"
        "    return items[start:start + page_size]\n"
    )
    result = run_grader(app)
    assert result.returncode == 1
    assert "page_size=1.0" in result.stderr
