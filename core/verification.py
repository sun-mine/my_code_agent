"""Evidence checks and isolated, exact-match edits for scheduled agents."""
from pathlib import Path
from tempfile import TemporaryDirectory

from core.planning import safe_file
from components.runtime_store import digest


class Blocked(Exception):
    """Execution cannot continue without input, permission or budget."""


def fingerprint(root, name):
    p = safe_file(root, name)
    if not p.exists():
        return None
    if p.stat().st_size > 1024 * 1024:
        raise Blocked(f"{name} 超过规划节点的单文件限制（1 MiB）")
    return digest(p.read_bytes().hex())


def versions(root, node):
    return {p: fingerprint(root, p) for p in sorted(set(node["read_set"] + node["write_set"]))}


def stage(original, writes, edits):
    """Only declared files enter the private directory. Children have no shell or host writes."""
    with TemporaryDirectory(prefix="agent-node-") as temp:
        for name, value in original.items():
            if value is not None:
                p = safe_file(temp, name)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(value.encode("utf-8"))
        for edit in edits:
            name = edit["path"]
            if name not in writes:
                raise Blocked(f"子任务越界写入 {name}")
            p = safe_file(temp, name)
            before, after = edit["old_text"], edit["new_text"]
            if p.exists():
                text = p.read_bytes().decode("utf-8")
                if not before or text.count(before) != 1:
                    raise ValueError(f"{name} 的修改位置不唯一或已变化")
                after = text.replace(before, after, 1)
            elif before:
                raise ValueError(f"{name} 尚不存在，创建文件时 old_text 必须为空")
            p.parent.mkdir(parents=True, exist_ok=True)
            if len(after.encode("utf-8")) > 1024 * 1024:
                raise Blocked(f"{name} 超过规划节点的单文件限制（1 MiB）")
            p.write_bytes(after.encode("utf-8"))
        return {name: safe_file(temp, name).read_bytes().decode("utf-8")
                if safe_file(temp, name).exists() else None for name in original}


def inspect_files(node, files):
    evidence = []
    for check in node["checks"]:
        kind = check["kind"]
        if kind in ("test", "behavior"):
            continue
        path, expected = check["path"], check["expected"]
        actual = files[path]
        passed = actual is not None and (
            kind == "exists" or (expected in actual) == (kind == "contains"))
        evidence.append(dict(expected=check, observed="missing" if actual is None else
                             {"content_hash": digest(actual), "matched": expected in actual},
                             verdict="passed" if passed else "failed"))
    return evidence
