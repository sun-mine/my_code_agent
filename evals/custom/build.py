"""Materialize task wrappers and freeze the first-party suite: --write or --check."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
TEST_SCRIPT = """#!/bin/sh
mkdir -p /logs/verifier
if python3 -I -B /tests/grader.py --app /app --report /logs/verifier/custom-grading.json; then
    status=0
    reward=1
else
    status=1
    reward=0
fi
printf '%s\\n' "$reward" > /logs/verifier/reward.txt
exit "$status"
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def files_under(root):
    return sorted(p for p in root.rglob("*") if p.is_file()
                  and "__pycache__" not in p.parts and p.suffix != ".pyc" and p.name != ".DS_Store")


def safe_name(name):
    path = Path(name)
    if not name or path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError(f"invalid relative path: {name!r}")
    return path.as_posix()


def registry(root=HERE):
    data = json.loads((root / "suite.json").read_text())
    tasks = data["tasks"]
    ids = [task["id"] for task in tasks]
    if len(ids) != 20 or len(set(ids)) != 20 or any(safe_name(i) != i or "/" in i for i in ids):
        raise ValueError("suite must declare exactly 20 unique task directory names")
    categories = Counter(task["category"] for task in tasks)
    if len(categories) != 5 or set(categories.values()) != {4}:
        raise ValueError("suite must have five categories with four tasks each")
    if Counter(task["split"] for task in tasks) != {"dev": 12, "final": 8}:
        raise ValueError("suite must have 12 dev and 8 final tasks")
    for category in categories:
        if {t["split"] for t in tasks if t["category"] == category} != {"dev", "final"}:
            raise ValueError(f"category absent from a split: {category}")
    return data


def compiled_spec(task, directory):
    spec = json.loads((directory / "tests/case.json").read_text())
    if spec.get("kind") not in {"rpc", "artifact"} or not spec.get("checks"):
        raise ValueError(f"{task['id']}: require rpc/artifact and nonempty checks")
    allowed = {safe_name(name) for name in spec["allowed_changes"]}
    protected = {}
    environment = directory / "environment"
    for path in files_under(environment):
        if path.is_symlink():
            raise ValueError(f"symlink in fixture: {path}")
        name = path.relative_to(environment).as_posix()
        if name not in allowed and name not in {"Dockerfile", ".dockerignore"}:
            protected[name] = digest(path.read_bytes())
    if spec["kind"] == "rpc":
        client = safe_name(spec["client"])
        if client not in protected:
            raise ValueError(f"{task['id']}: JSON client must be an immutable fixture")
    for check in spec["checks"]:
        if not check.get("name") or "expected" not in check:
            raise ValueError(f"{task['id']}: malformed check")
        if spec["kind"] == "rpc" and "input" not in check:
            raise ValueError(f"{task['id']}: RPC check needs input")
        if spec["kind"] == "artifact" and safe_name(check["path"]) not in allowed:
            raise ValueError(f"{task['id']}: artifact must be a declared output")
    if spec.get("recovery_evidence"):
        safe_name(spec["recovery_evidence"]["path"])
    return {**spec, **task, "protected_files": protected,
            "fixture_files": [p.relative_to(environment).as_posix() for p in files_under(environment)]}


def task_config(task):
    return f'''schema_version = "1.4"

[task]
name = "code-agent/{task['id']}"
version = "1.0.0"
description = "First-party {task['category']} task: {task['id']}"
authors = [{{ name = "Code Agent" }}]
keywords = ["python", "first-party", "{task['category']}"]

[metadata]
category = "{task['category']}"
split = "{task['split']}"

[verifier]
timeout_sec = 90.0
environment_mode = "shared"

[agent]
timeout_sec = 300.0

[environment]
build_timeout_sec = 180.0
workdir = "/app"
'''.encode()


def build(root=HERE, *, write=False):
    data = registry(root)
    grader = (root / "_grader.py").read_bytes()
    frozen = []
    for task in data["tasks"]:
        directory = root / "tasks" / task["id"]
        for name in ("instruction.md", "environment/Dockerfile", "solution/solve.sh", "tests/case.json"):
            if not (directory / name).is_file():
                raise ValueError(f"{task['id']}: missing {name}")
        spec = compiled_spec(task, directory)
        generated = {"task.toml": task_config(task), "tests/grader.py": grader,
                     "tests/test.sh": TEST_SCRIPT.encode(), "tests/grading.json": encoded(spec)}
        for name, content in generated.items():
            path = directory / name
            if write:
                path.write_bytes(content)
            elif not path.is_file() or path.read_bytes() != content:
                raise ValueError(f"stale generated task file: {path}; run build --write")
        frozen.append({**task, "files": {
            p.relative_to(directory).as_posix(): digest(p.read_bytes()) for p in files_under(directory)}})
    payload = {"name": data["name"], "version": data["version"], "tasks": frozen}
    lock = {**payload, "manifest_sha256": digest(encoded(payload))}
    path = root / "suite.lock.json"
    if write:
        path.write_bytes(encoded(lock))
    elif not path.is_file() or json.loads(path.read_text()) != lock:
        raise ValueError("suite content differs from frozen lock; review and run build --write")
    return lock


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="materialize and freeze reviewed tasks")
    mode.add_argument("--check", action="store_true", help="check current files against the freeze")
    args = parser.parse_args(argv)
    try:
        lock = build(write=args.write)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Suite validation failed: {exc}\n")
    print(f"{len(lock['tasks'])} tasks | dev=12 final=8 | SHA256 {lock['manifest_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
