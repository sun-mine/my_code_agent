"""Read-only tools over the coordinator's versioned inputs, without filesystem access."""
from components.command_runner import ToolResult
from core.planning import TEXT, obj
from core.tool_runtime import ToolStep

WORKER_ROUNDS = 8
PAGE = 3000


def worker_inputs(files):
    """Inline small files for one-turn delivery. Page larger inputs on demand."""
    remaining = 24000
    inputs = {}
    for path, text in files.items():
        if text is None or len(text) <= min(12000, remaining):
            inputs[path] = text
            remaining -= len(text or "")
        else:
            inputs[path] = {"characters": len(text), "paged": True}
    return inputs


def snapshot_step(files):
    paths = [path for path, value in files.items() if value is not None]
    if not paths:
        return ToolStep([], {})
    path_schema = {"type": "string", "enum": paths}
    offset = {"type": "integer", "minimum": 0}
    definitions = [
        {"name": "read_file",
         "description": f"Read up to {PAGE} characters of the node snapshot at zero-based offset.",
         "input_schema": obj({"path": path_schema, "offset": offset}, ["path"])},
        {"name": "grep",
         "description": "Find a literal in one snapshot file. Returns character offsets for read_file.",
         "input_schema": obj({"path": path_schema, "pattern": TEXT, "offset": offset},
                             ["path", "pattern"])},
    ]

    def read_file(path, offset=0):
        return ToolResult(files[path][offset:offset + PAGE])

    def grep(path, pattern, offset=0):
        matches = []
        while len(matches) < 50:
            index = files[path].find(pattern, offset)
            if index < 0:
                break
            matches.append(index)
            offset = index + len(pattern)
        return str(matches)

    return ToolStep(definitions, {"read_file": read_file, "grep": grep})
