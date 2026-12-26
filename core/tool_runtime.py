"""One captured set of bindings per model decision, shared by all dispatch paths."""
import inspect
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from functools import lru_cache

from jsonschema import Draft202012Validator

from components.command_runner import ToolResult
from components.compactor import preview, estimate_tokens
from components.runtime_store import digest, redact


PARALLEL_READS = frozenset({"read_file", "list_files", "glob", "grep", "lookup_symbol", "read_artifact"})
READ_ONLY = PARALLEL_READS | {"memory_recall", "memory_search", "memory_query_experience",
    "memory_stats", "memory_session_context", "memory_working_context", "task_list", "task_get",
    "safety_list_checkpoints", "safety_assess_risk", "safety_audit_log", "safety_history",
    "safety_stats", "worktree_list", "worktree_status", "worktree_events", "list_teammates",
    "check_background", "load_skill"}
LOCAL = {"submit_plan", "load_tools", "choices", "TodoWrite", "compress", "idle"}
PLANNING = PARALLEL_READS | {"submit_plan", "TodoWrite", "load_tools", "choices", "memory_recall", "memory_search"}


@lru_cache(maxsize=256)
def _validator(encoded):
    schema = json.loads(encoded)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def failed(reason, message):
    result = ToolResult(f"Error: {message}", is_error=True)
    result.status = reason
    return result


class ToolStep:
    def __init__(self, definitions, handlers, *, allowed=None, current=None):
        self.id = uuid.uuid4().hex
        self._current = current or (lambda: (definitions, handlers))
        self.allowed = allowed
        self.schemas = {}
        self.bindings = {}
        for tool in definitions:
            name = tool["name"]
            if allowed is not None and name not in allowed:
                continue
            if name in self.schemas:
                raise ValueError(f"Duplicate tool definition: {name}")
            self.schemas[name] = deepcopy(tool)
            self.bindings[name] = handlers.get(name)
        self.tools = deepcopy(list(self.schemas.values()))
        self.version = digest(self.tools)

    def active(self, name):
        definitions, handlers = self._current()
        return ((self.allowed is None or name in self.allowed)
                and name in self.schemas and self.bindings[name] is not None
                and handlers.get(name) is self.bindings[name]
                and any(t == self.schemas[name] for t in definitions))


def ordered_batch(blocks, invoke, workers):
    """Consecutive safe reads may overlap. Completion order never changes model order."""
    i = 0
    while i < len(blocks):
        end = i
        while end < len(blocks) and blocks[end].name in PARALLEL_READS:
            end += 1
        if workers > 1 and end - i > 1:
            with ThreadPoolExecutor(max_workers=min(workers, end-i)) as pool:
                yield from pool.map(invoke, blocks[i:end])
            i = end
        else:
            yield invoke(blocks[i])
            i += 1


def offload(store, op, output):
    if not store:
        return output
    details = dict(getattr(output, "details", {}))
    streams = getattr(output, "original_streams", None)
    if streams is not None:
        details.update(stdout=streams[0], stderr=streams[1])
    value = json.dumps(details, ensure_ascii=False) if details else str(output)
    if len(value) <= 4096:
        return output
    if "stdout" in details and "stderr" in details:
        raw = f"[stdout]\n{details['stdout']}\n[stderr]\n{details['stderr']}"
        short = {key: details[key] for key in ("exit_code", "timed_out", "cancelled", "duration")
                 if key in details}
        for key in ("stdout", "stderr"):
            short[key] = preview(redact(details[key]), 640)
    else:
        raw = value
        short = {"preview": preview(redact(value), 1200)}
    short.update(store.save_artifact(op, raw))
    return ToolResult(json.dumps(short, ensure_ascii=False),
                      is_error=getattr(output, "is_error", False), **short)


class ToolExecutor:
    def __init__(self, *, run, emit, token, deadline, limit, approve=None, store=None,
                 readonly=(), on_usage=None, remaining=None, window=128000):
        self.run, self.emit, self.token = run, emit, token
        self.deadline, self.limit = deadline, limit
        self.approve, self.store = approve, store
        self.readonly = READ_ONLY | set(readonly)
        self.on_usage, self.remaining = on_usage, remaining
        self._lock = threading.RLock()
        self._seen = set()
        self._reads = set()
        self.window = window
        self.calls = 0
        self.exhausted = False
        self.closed = False

    def request_budget(self, request):
        cap = self.window - self.window // 50
        if self.remaining:
            cap = min(cap, self.remaining())
        return min(8000, cap - estimate_tokens(request))

    def cancelled(self):
        return self.closed or self.token.is_cancelled or time.monotonic() >= self.deadline

    def execute(self, step, block, source="agent", agent_id="lead", parent=None, trace=None, precondition=None, reject=None):
        name = block.name
        call_id = uuid.uuid4().hex
        fields = dict(run_id=self.run, agent_id=agent_id, step_id=step.id, batch_id=step.id,
                      call_id=call_id, parent_call_id=parent, tool_use_id=block.id,
                      name=name, purpose=source, **(trace or {}))

        decided = False

        def event(kind, **more):
            nonlocal decided
            if kind == "tool_decided":
                decided = True
            self.emit(dict(type=kind, ts=time.time(), **fields, **more))

        event("tool_proposed")
        with self._lock:
            key = (step.id, block.id)
            if key in self._seen:
                result = failed("duplicate", "Duplicate call ID")
            elif self.calls >= self.limit:
                self.exhausted = True
                result = failed("budget", "max_tool_calls")
            else:
                self.calls += 1
                self._seen.add(key)
                result = None
        if result is None and reject:
            result = failed("invalid", reject)
        if result is None:
            result = self._invoke(step, block, call_id, event, fields, precondition)
        status = getattr(result, "status", None)
        if status is None:
            status = ("cancelled" if getattr(result, "cancelled", False) else
                      "timeout" if getattr(result, "timed_out", False) else
                      "failed" if getattr(result, "is_error", False) else "success")
        if not decided:
            event("tool_decided", decision="blocked", reason=status)
        if self.store:
            self.store.commit_result(self.run, {**fields, "is_error": result.is_error,
                "status": status, "content": result.model_content(), "unknown": status == "unknown"},
                settle=bool(getattr(result, "_settle_intent", False)))
        event("tool_resolved", status=status, artifact_id=getattr(result, "artifact_id", None))
        return result

    def _invoke(self, step, block, op, event, fields, precondition):
        name = block.name
        args = deepcopy(block.input)
        if not step.active(name):
            return failed("unavailable", f"Tool {name} is not available in this step")
        schema = step.schemas[name].get("input_schema", {"type": "object"})
        if not isinstance(args, dict) or any(not isinstance(k, str) or k.startswith("_") for k in args):
            return failed("invalid", "Expected public object fields")
        try:
            error = next(_validator(json.dumps(schema, sort_keys=True)).iter_errors(args), None)
            if error:
                return failed("invalid", f"{error.json_path}: {error.message[:240]}")
        except Exception as exc:
            return failed("invalid", f"Schema validation failed: {exc}")
        write = name not in self.readonly and name not in LOCAL
        if self.cancelled() or (self.remaining and self.remaining() <= 0):
            return ToolResult("Error: Cancelled", is_error=True, cancelled=True)
        if write and self.approve and not self.approve(block.id, name, deepcopy(args)):
            event("tool_decided", decision="denied")
            return failed("denied", "[用户已跳过此操作]")
        if not step.active(name) or args != block.input:
            return failed("revoked", "Binding or input changed while waiting")
        if self.cancelled() or (self.remaining and self.remaining() <= 0):
            return ToolResult("Error: Cancelled", is_error=True, cancelled=True)
        if precondition and not precondition():
            return failed("revoked", "Input version changed while waiting")
        signature = digest([name, args])
        with self._lock:
            repeated = signature in self._reads
            if write:
                self._reads.clear()
            elif name in PARALLEL_READS:
                self._reads.add(signature)
        event("tool_decided", decision="allowed", repeated_read=repeated)
        if write and self.store and not self.store.begin(self.run, op, signature):
            return failed("unknown", "Previous outcome unknown. Verify state before repeating.")
        start = time.monotonic()
        public_args = deepcopy(args)
        try:
            handler = step.bindings[name]
            parameters = inspect.signature(handler).parameters
            extras = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values())
            if name in {"bash", "background_run"} and (extras or "timeout" in parameters):
                args["timeout"] = max(.01, min(float(args.get("timeout", 120)), self.deadline-start))
            internal = {"_cancel_token": self.token, "_run_id": self.run}
            if name == "write_file" and fields["purpose"] == "plan":
                internal["_exact_text"] = True
            if name in {"task", "spawn_teammate"}:
                internal.update(_executor=self, _parent_call=op, _parent_step=step)
            args.update({k: v for k, v in internal.items() if extras or k in parameters})
            if self.cancelled() or not step.active(name):
                result = ToolResult("Error: Tool cancelled", is_error=True, cancelled=True)
            else:
                event("tool_start", input=public_args)
                result = handler(**args)
            if not isinstance(result, ToolResult):
                text = str(result)
                result = ToolResult(text, is_error=text.lstrip().startswith(("Error:", "Failed ", "Unknown tool:")))
        except Exception as exc:
            result = failed("failed", str(exc))
        unknown = write and (getattr(result, "timed_out", False) or getattr(result, "cancelled", False)
                             or getattr(result, "status", "") == "failed")
        if name != "read_artifact" and "read_artifact" in step.schemas:
            result = offload(self.store, op, result)
        if unknown:
            result.status = "unknown"
        result._settle_intent = write and not unknown
        event("tool_attempt_finished", duration_ms=round((time.monotonic()-start)*1000, 3),
              is_error=result.is_error)
        return result
