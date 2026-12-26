import os
from contextvars import ContextVar
from functools import wraps
import fnmatch
import json
from pathlib import Path

from components.command_runner import (
    CancellationToken, ToolResult, command_error, run_command,
)

CATEGORY = "core"

_workdir = Path.cwd()
_bound_root = ContextVar("tool_root", default=None)


def get_workdir() -> Path:
    return _bound_root.get() or _workdir


def set_workdir(path):
    global _workdir
    _workdir = Path(path).resolve()


def safe_path(p: str) -> Path:
    path = (get_workdir() / p).resolve()
    try:
        relative = path.relative_to(get_workdir())
    except ValueError:
        raise ValueError(f"Path escapes workspace: {p}")
    if tuple(os.path.normcase(s) for s in relative.parts[:2]) == (".agent", "runtime"):
        raise ValueError("Use read_artifact to access retained output")
    return path


def run_bash(
    command: str,
    timeout: float = 120,
    cancellation_token: CancellationToken = None,
) -> str:
    dangerous = ["rm -rf /", "sudo ", "shutdown", "reboot",
                 "mkfs", "dd if=", ":(){ :|:& };:", "chmod 777 /"]
    if any(d in command for d in dangerous):
        return command_error("Error: Dangerous command blocked")
    try:
        return run_command(
            command,
            cwd=get_workdir(),
            timeout=timeout,
            cancellation_token=cancellation_token,
        )
    except Exception as e:
        return command_error(f"Error: {e}")

def run_read(path: str, limit: int = None) -> str:
    try:
        lines = safe_path(path).read_text().splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... ({len(lines) - limit} more)"]
        text = "\n".join(lines)
        return ToolResult(text if _bound_root.get() else text[:50000])
    except Exception as e:
        return ToolResult(f"Error: {e}", is_error=True)

def run_write(path: str, content: str, *, exact_text=False) -> str:
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        if exact_text:
            fp.write_bytes(content.encode("utf-8"))
        else:
            fp.write_text(content)
        if not exact_text and fp.read_text() != content.replace("\r\n", "\n").replace("\r", "\n"):
            return ToolResult(f"Error: Post-write verification failed for {path}", is_error=True)
        return f"Wrote {len(content)} bytes"
    except Exception as e:
        return ToolResult(f"Error: {e}", is_error=True)

def run_edit(path: str, old_text: str, new_text: str) -> str:
    try:
        fp = safe_path(path)
        c = fp.read_text()
        if old_text not in c:
            excerpt = c[:4000]
            suffix = "\n...[truncated; use read_file for the rest]" if len(c) > 4000 else ""
            return ToolResult(
                f"Error: Text not found in {path}. Read the current source before retrying; "
                f"old_text must match exactly.\nCurrent source:\n{excerpt}{suffix}",
                is_error=True,
            )
        updated = c.replace(old_text, new_text, 1)
        fp.write_text(updated)
        if fp.read_text() != updated.replace("\r\n", "\n").replace("\r", "\n"):
            return ToolResult(f"Error: Post-edit verification failed for {path}", is_error=True)
        return f"Edited {path}"
    except Exception as e:
        return ToolResult(f"Error: {e}", is_error=True)

def run_list_files(path: str = ".", depth: int = 2) -> str:
    try:
        target = safe_path(path) if path != "." else get_workdir()
        if not target.exists():
            return ToolResult(f"Error: path not found: {path}", is_error=True)
        lines = []
        prefix_len = len(str(get_workdir())) + 1
        for root, dirs, files in os.walk(str(target)):
            rel = str(root)[prefix_len:] or "."
            level = rel.count(os.sep)
            if level >= depth:
                dirs.clear()
            # Skip hidden and generated dependency/cache dirs during traversal.
            dirs[:] = [
                d for d in dirs
                if not d.startswith(".") and d not in {"node_modules", "__pycache__"}
            ]
            for f in sorted(files):
                if not f.startswith("."):
                    lines.append(os.path.join(rel, f))
        return "\n".join(lines[:500]) if lines else "(empty directory)"
    except Exception as e:
        return ToolResult(f"Error: {e}", is_error=True)

def run_glob(pattern: str, path: str = ".") -> str:
    try:
        base = safe_path(path) if path != "." else get_workdir()
        matches = []
        prefix_len = len(str(get_workdir())) + 1
        for root, dirs, files in os.walk(str(base)):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files:
                if not name.startswith(".") and fnmatch.fnmatch(name, pattern):
                    rel = str(Path(root))[prefix_len:] or "."
                    matches.append(os.path.join(rel, name))
        return "\n".join(matches[:200]) if matches else "(no matches)"
    except Exception as e:
        return ToolResult(f"Error: {e}", is_error=True)

def run_grep(pattern: str, path: str = ".", glob: str = None) -> str:
    try:
        import re
        base = safe_path(path) if path != "." else get_workdir()
        regex = re.compile(pattern)
        results = []
        prefix_len = len(str(get_workdir())) + 1
        for root, dirs, files in os.walk(str(base)):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in sorted(files):
                if name.startswith("."):
                    continue
                if glob and not fnmatch.fnmatch(name, glob):
                    continue
                fpath = Path(root) / name
                if not fpath.resolve().is_relative_to(get_workdir()):
                    continue
                if fpath.stat().st_size > 500 * 1024:
                    continue
                try:
                    for i, line in enumerate(fpath.read_text(errors="replace").splitlines(), 1):
                        if regex.search(line):
                            rel_path = str(fpath)[prefix_len:] or name
                            results.append(f"{rel_path}:{i}: {line.strip()[:200]}")
                            if len(results) >= 100:
                                break
                    if len(results) >= 100:
                        break
                except Exception:
                    continue
        return "\n".join(results) if results else "(no matches)"
    except Exception as e:
        return ToolResult(f"Error: {e}", is_error=True)


def run_lookup_symbol(symbol: str, path: str = ".") -> str:
    from components.code_lookup import lookup_symbol
    try:
        return json.dumps(lookup_symbol(get_workdir(), symbol, path), ensure_ascii=False)
    except (OSError, ValueError) as exc:
        return ToolResult(f"Error: {exc}", is_error=True)

BASE_TOOLS = [
    {"name": "lookup_symbol", "description": "Locate Python function/class definitions, text reference candidates and nearby imports. Returns workspace paths and line numbers; not a call graph. Use grep for other languages.",
     "input_schema": {"type": "object", "properties": {"symbol": {"type": "string"}, "path": {"type": "string"}}, "required": ["symbol"]}},
    {"name": "bash", "description": "Run a shell command.",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": "Read file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]}},
    {"name": "write_file", "description": "Write file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "edit_file", "description": "Edit file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}},
    {"name": "list_files", "description": "List files in a directory.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "depth": {"type": "integer"}}}},
    {"name": "glob", "description": "Find files matching a pattern.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}}, "required": ["pattern"]}},
    {"name": "grep", "description": "Search file contents with a regex pattern.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}, "glob": {"type": "string"}}, "required": ["pattern"]}},
    {"name": "load_tools", "description": "Load additional tool categories on demand. Use when you need tools not in the core set. Categories: task, memory, safety, team, worktree, system (compress/skill/background). Can load multiple separated by comma.",
     "input_schema": {"type": "object", "properties": {"categories": {"type": "string", "description": "Comma-separated categories: task,memory,safety,team,worktree,system"}}, "required": ["categories"]}},
]

BASE_HANDLERS = {
    "lookup_symbol": lambda **kw: run_lookup_symbol(kw["symbol"], kw.get("path", ".")),
    "bash": lambda **kw: run_bash(
        kw["command"], kw.get("timeout", 120), kw.get("_cancel_token")
    ),
    "read_file": lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"], exact_text=kw.get("_exact_text", False)),
    "edit_file": lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "list_files": lambda **kw: run_list_files(kw.get("path", "."), kw.get("depth", 2)),
    "glob": lambda **kw: run_glob(kw["pattern"], kw.get("path", ".")),
    "grep": lambda **kw: run_grep(kw["pattern"], kw.get("path", "."), kw.get("glob")),
}

def get_tools():
    return BASE_TOOLS

def create_handlers(**ctx):
    config = ctx.get("config")
    root = Path(config.workdir if config else get_workdir()).resolve()

    def bind(fn):
        @wraps(fn)
        def invoke(**kw):
            token = _bound_root.set(root)
            try:
                return fn(**kw)
            finally:
                _bound_root.reset(token)
        return invoke
    return {name: bind(fn) for name, fn in BASE_HANDLERS.items()}
