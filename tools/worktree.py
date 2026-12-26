import subprocess
from pathlib import Path

CATEGORY = "worktree"
from components.worktree_manager import WorktreeManager
from components.event_bus import EventBus

WORKTREE_TOOLS = [
    {"name": "worktree_create", "description": "Create worktree.", "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "task_id": {"type": "integer"}, "base_ref": {"type": "string"}}, "required": ["name"]}},
    {"name": "worktree_list", "description": "List worktrees.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "worktree_status", "description": "Show worktree status.", "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "worktree_run", "description": "Run command in worktree.", "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "command": {"type": "string"}}, "required": ["name", "command"]}},
    {"name": "worktree_keep", "description": "Keep worktree.", "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "worktree_remove", "description": "Remove worktree.", "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "force": {"type": "boolean"}, "complete_task": {"type": "boolean"}}, "required": ["name"]}},
    {"name": "worktree_events", "description": "List lifecycle events.", "input_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
]

def create_handlers(**ctx):
    config = ctx.get("config")
    if not config:
        return {}
    # Creating the worktree index is a side effect. Defer it until first use.
    repo = Path(config.workdir).resolve()
    try:
        if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=repo,
                          capture_output=True, timeout=5).stdout.strip() != b"true":
            return {}
    except (OSError, subprocess.TimeoutExpired):
        return {}
    manager = None

    def get_worktrees():
        nonlocal manager
        if manager is None:
            manager = WorktreeManager(repo, ctx.get("task_manager"),
                                      EventBus(repo / ".worktrees" / "events.jsonl"))
        return manager

    return {
        "worktree_create": lambda **kw: get_worktrees().create(kw["name"], kw.get("task_id"), kw.get("base_ref", "HEAD")),
        "worktree_list": lambda **kw: get_worktrees().list_all(),
        "worktree_status": lambda **kw: get_worktrees().status(kw["name"]),
        "worktree_run": lambda **kw: get_worktrees().run(
            kw["name"], kw["command"], kw.get("_cancel_token")
        ),
        "worktree_keep": lambda **kw: get_worktrees().keep(kw["name"]),
        "worktree_remove": lambda **kw: get_worktrees().remove(kw["name"], kw.get("force", False), kw.get("complete_task", False)),
        "worktree_events": lambda **kw: get_worktrees().events.list_recent(kw.get("limit", 20)),
    }


def get_tools():
    return WORKTREE_TOOLS
