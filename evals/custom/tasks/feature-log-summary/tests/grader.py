"""Materialized into each task's tests/grader.py by build.py.

The trusted parent checks artifacts or JSON responses; candidate code only
executes in child processes. This is not a hostile-root security boundary.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


class GradingFailure(Exception):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def relative_path(root, name):
    path = Path(name)
    if not name or path.is_absolute() or ".." in path.parts:
        raise GradingFailure(f"invalid relative task path: {name}")
    target = root / path
    if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
        raise GradingFailure(f"task path escapes workspace: {name}")
    return target


def verify_protected_files(app, spec):
    for name, expected in spec["protected_files"].items():
        path = relative_path(app, name)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise GradingFailure(f"protected file was modified: {name}")
    allowed = set(spec.get("fixture_files", spec["protected_files"])) | set(spec.get("allowed_changes", []))
    runtime = {".agent", ".errors", ".transcripts", ".git", "__pycache__"}
    if spec.get("recovery_evidence"):
        runtime.add(".recovery")
    for path in app.rglob("*"):
        name = path.relative_to(app).as_posix()
        if path.is_symlink():
            raise GradingFailure(f"symlink in workspace: {name}")
        if not path.is_file():
            continue
        parts = path.relative_to(app).parts
        if name not in allowed and not (parts[0] in runtime or "__pycache__" in parts):
            raise GradingFailure(f"undeclared file in workspace: {name}")


def invoke_client(app, spec, request):
    client = relative_path(app, spec["client"])
    try:
        # Load trusted stdlib before adding the candidate path. A fresh cache
        # prefix also prevents candidate-supplied bytecode from replacing source.
        script = ("import sys,json,copy,runpy; sys.path.append(sys.argv[1]); "
                  "runpy.run_path(sys.argv[2], run_name='__main__')")
        with tempfile.TemporaryDirectory(prefix="custom-grader-cache-") as cache:
            completed = subprocess.run(
                [sys.executable, "-I", "-B", "-X", f"pycache_prefix={cache}",
                 "-c", script, str(app), str(client)], cwd=app,
                input=canonical(request), text=True, capture_output=True,
                timeout=3, check=False,
            )
    except subprocess.TimeoutExpired as exc:
        raise GradingFailure("client timed out") from exc
    if completed.returncode != 0:
        raise GradingFailure(f"client exited with {completed.returncode}: {completed.stderr[-500:]}")
    if not completed.stdout.strip():
        raise GradingFailure("client exited successfully but produced empty stdout")
    try:
        return json.loads(completed.stdout)
    except ValueError as exc:
        raise GradingFailure("client stdout was not exactly one valid JSON value") from exc


def recovery_evidence(app, spec):
    declaration = spec.get("recovery_evidence")
    # Workspace logs are candidate-writable diagnostics, not trusted evidence
    # of an Agent's actions. Never publish them as an Agent recovery rate.
    result = {"check_log_instrumented": bool(declaration), "check_log_error": False,
              "check_log_error_then_ok": False}
    if not declaration:
        return result
    try:
        events = json.loads(relative_path(app, declaration["path"]).read_text())
        if not isinstance(events, list):
            return result
        statuses = [event.get("status") for event in events if isinstance(event, dict)]
        first_error = statuses.index("error") if "error" in statuses else None
        result["check_log_error"] = first_error is not None
        result["check_log_error_then_ok"] = (first_error is not None and "ok" in statuses[first_error + 1:]
                                        and len(events) >= declaration.get("minimum_events", 2))
    except (OSError, ValueError, GradingFailure):
        pass
    return result


def run_visible_tests(app, spec):
    names = spec.get("visible_tests", [])
    if not names:
        return
    # Import unittest before exposing the candidate directory to avoid a
    # local unittest.py shadowing the trusted test runner.
    script = (
        "import unittest,sys,json; sys.path.append(sys.argv[1]); "
        "suite=unittest.defaultTestLoader.loadTestsFromNames(sys.argv[2:]); "
        "r=unittest.TextTestRunner(stream=sys.stderr).run(suite); "
        "print(json.dumps({'run':r.testsRun,'ok':r.wasSuccessful()}))"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="custom-visible-cache-") as cache:
            result = subprocess.run([sys.executable, "-I", "-B", "-X", f"pycache_prefix={cache}",
                                     "-c", script, str(app), *names],
                                    cwd=app, text=True, capture_output=True, timeout=10)
        evidence = json.loads(result.stdout)
    except (subprocess.TimeoutExpired, ValueError) as exc:
        raise GradingFailure("visible tests did not produce valid test evidence") from exc
    if (result.returncode != 0 or evidence.get("ok") is not True
            or evidence.get("run") != spec["visible_test_count"]):
        raise GradingFailure(f"visible tests failed: {result.stderr[-1000:]}")


def grade(app, spec):
    result = {"task_id": spec["id"], "category": spec["category"], "split": spec["split"],
              "passed": False, "checks_passed": 0, "checks_total": len(spec["checks"])}
    # Evidence is read before hidden probes, so probes cannot count as Agent recovery.
    result.update(recovery_evidence(app, spec))
    try:
        verify_protected_files(app, spec)
        for check in spec["checks"]:
            if spec["kind"] == "artifact":
                path = relative_path(app, check["path"])
                try:
                    actual = json.loads(path.read_text())
                except (OSError, ValueError) as exc:
                    raise GradingFailure(f"{check['name']}: missing or invalid artifact") from exc
            else:
                actual = invoke_client(app, spec, check["input"])
            if canonical(actual) != canonical(check["expected"]):
                raise GradingFailure(f"{check['name']}: expected {check['expected']!r}, got {actual!r}")
            result["checks_passed"] += 1
        run_visible_tests(app, spec)
        verify_protected_files(app, spec)
        result["passed"] = True
    except (GradingFailure, OSError, ValueError) as exc:
        result["error"] = str(exc)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=Path("/app"))
    parser.add_argument("--case", type=Path, default=Path(__file__).with_name("grading.json"))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    spec = json.loads(args.case.read_text())
    result = grade(args.app.resolve(), spec)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(("PASS: " if result["passed"] else "FAIL: ") + result.get("error", spec["id"]),
          file=sys.stdout if result["passed"] else sys.stderr)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
