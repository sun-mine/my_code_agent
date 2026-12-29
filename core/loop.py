import json
from pathlib import Path
import re
import threading
import time
import uuid
from typing import List, Dict, Any, Callable, Optional
from anthropic import Anthropic
from anthropic.types import TextBlock, ToolUseBlock
from components.compactor import auto_compact, estimate_tokens
from components.runtime_store import RuntimeStore, ARTIFACT_TOOL, digest
from core.context_runtime import ContextBuilder
from core import planning
from core.orchestrator import Orchestrator, Requests
from core.tool_runtime import ToolStep, ToolExecutor, ordered_batch, PLANNING, failed
from components.background_manager import BackgroundManager
from components.command_runner import CancellationToken, ToolResult
from components.message_bus import MessageBus
from core.continuation import needs_action_continuation, continuation_prompt, unfinished_notice
from core.run_policy import RunLimits, RunBudgetExceeded
from core.response_language import (
    request_language, response_language_instructions, response_language_reminder,
    with_response_language_reminder,
)

class AgentInterrupted(Exception):
    """用户中断执行异常"""
    pass


# Tools where plain text content maps to a specific parameter
_PRIMARY_PARAM: Dict[str, str] = {
    'bash': 'command',
    'background_run': 'command',
    'read_file': 'path',
    'list_files': 'path',
    'glob': 'pattern',
    'grep': 'pattern',
    'lookup_symbol': 'symbol',
    'write_file': 'path',       # plain text → path; multi-param needs key:value
    'edit_file': 'path',
    'task': 'prompt',
    'TodoWrite': 'items',
    'memory_store': 'key',
    'memory_recall': 'query',
    'memory_search': 'query',
    'safety_checkpoint': 'name',
    'task_create': 'subject',
    'task_get': 'task_id',
    'claim_task': 'task_id',
    'load_skill': 'name',
    'broadcast': 'content',
    'send_message': 'content',
    'spawn_teammate': 'prompt',
    'shutdown_request': 'teammate',
    'choices': 'options',
}


def _strip_xml_tools(text: str, known_tools: set) -> str:
    """Remove XML-style tool call tags from text for clean display."""
    if not known_tools:
        return text
    tool_names_pat = '|'.join(re.escape(t) for t in sorted(known_tools, key=len, reverse=True))
    pattern = re.compile(rf'<({tool_names_pat})>.*?</\1>', re.DOTALL)
    return pattern.sub('', text).strip()


def _parse_choices_options(raw: str) -> list:
    """Parse choices XML body into structured options list.

    Format: each non-empty line is 'id: label' or 'id: label\\n description'
    """
    options = []
    lines = raw.strip().split('\n')
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        if ':' in line:
            opt_id, label = line.split(':', 1)
            opt_id = opt_id.strip()
            label = label.strip()
        else:
            opt_id = label = line
        description = ''
        i += 1
        # Collect description lines until next ':' line or empty line
        while i < len(lines):
            nl = lines[i].strip()
            if not nl:
                i += 1
                break
            if ':' in nl and nl.split(':', 1)[0].strip() not in ('-', '*'):
                break
            description += nl + '\n'
            i += 1
        options.append({
            "id": opt_id,
            "label": label,
            "description": description.strip() or None,
        })
    return options


def _try_parse_json(value: str):
    """Attempt to parse a string as JSON; return parsed value on success, original string on failure."""
    stripped = value.strip()
    if not stripped or stripped[0] not in '[{':
        return value
    try:
        return json.loads(stripped)
    except (json.JSONDecodeError, ValueError):
        return value


def _parse_xml_tool_calls(text: str, known_tools: set) -> list:
    """Parse XML-style tool calls from DeepSeek text output.

    Handles three formats:
      1. <tool_name>plain text content</tool_name>
      2. <tool_name>key1: value1 key2: value2</tool_name>
      3. <tool_name><param>value</param></tool_name>

    Returns a list of dicts: {"name": str, "input": dict}
    """
    results = []
    tool_names_pat = '|'.join(re.escape(t) for t in sorted(known_tools, key=len, reverse=True))
    if not tool_names_pat:
        return results

    # Find all XML tool blocks: <tool_name>...</tool_name>
    pattern = re.compile(
        rf'<({tool_names_pat})>\s*(.*?)\s*</\1>',
        re.DOTALL
    )

    if pattern.sub("", text).strip():
        return []
    for match in pattern.finditer(text):
        tool_name = match.group(1)
        body = match.group(2).strip()
        if not body:
            continue
        params: Dict[str, Any] = {}

        # Format 3: nested <param>value</param> tags
        nested = re.findall(r'<(\w+)>(.*?)</\1>', body, re.DOTALL)
        if nested:
            for k, v in nested:
                params[k] = _try_parse_json(v.strip())
            if params:
                results.append({"name": tool_name, "input": params})
                continue

        # Format 2: key:value pairs (e.g. "file_path: /x content: hello")
        kv_pattern = re.compile(r'(\w+):\s*(.+?)(?=\s+\w+:\s|\s*$)', re.DOTALL)
        kv_matches = kv_pattern.findall(body)
        if kv_matches:
            for k, v in kv_matches:
                # Normalize common aliases
                k_norm = {'file_path': 'path', 'command_line': 'command',
                          'search_pattern': 'pattern', 'prompt_text': 'prompt'}.get(k, k)
                params[k_norm] = _try_parse_json(v.strip())
            if params:
                results.append({"name": tool_name, "input": params})
                continue

        # Format 1: plain text → map to primary parameter
        primary = _PRIMARY_PARAM.get(tool_name)
        if primary:
            params[primary] = _try_parse_json(body)
            results.append({"name": tool_name, "input": params})

    return results


class _SyntheticToolUse:
    """Minimal object that mimics anthropic.types.ToolUseBlock for parsed XML tool calls."""
    type = "tool_use"

    def __init__(self, id: str, name: str, input: dict):
        self.id = id
        self.name = name
        self.input = input


class AgentLoop:
    def __init__(
        self,
        client: Anthropic,
        model: str,
        system: str,
        tools: List[Dict],
        tool_handlers: Dict[str, Callable],
        bg: BackgroundManager,
        bus: MessageBus,
        todo_manager=None,
        token_threshold: int = 100000,
        event_callback: Optional[Callable[[Dict], None]] = None,
        approval_callback: Optional[Callable[[str, str, Dict], bool]] = None,
        tool_loader: Optional[Callable[[list], tuple]] = None,
        limits: Optional[RunLimits] = None,
        verification_command: Optional[str] = None,
        action_continuation: bool = True,
        context_tools: Optional[Callable[[Any], list]] = None,
        read_only_tools=(),
        workspace=None,
        context_window=128000,
        read_workers=1,
        xml_tools=False,
        auto_compaction=True,
        context_providers=(),
        adaptive_planning=False,
        plan_workers=2, max_replans=2, parallel_writes=False,
        evolution=None,
    ):
        self.evolution = evolution
        self._trial = None
        self.client = client
        self.model = model
        self.system = system
        self.adaptive_planning = bool(adaptive_planning and workspace)
        self.plan_workers = max(1, min(8, plan_workers))
        self.max_replans = max_replans
        self.parallel_writes = parallel_writes
        if self.adaptive_planning:
            tools = [*tools, planning.SUBMIT]
            tool_handlers = dict(tool_handlers)
        self.tools = tools
        self.tool_handlers = tool_handlers
        self.bg = bg
        self.bus = bus
        self.todo = todo_manager
        self.token_threshold = token_threshold
        self.event_callback = event_callback  # 实时事件回调（前端推送用）
        self.approval_callback = approval_callback  # 工具审批回调
        self.tool_loader = tool_loader  # 按需加载工具回调: (categories) -> (new_tools, new_handlers)
        self.limits = limits or RunLimits()
        self.verification_command = verification_command
        self.action_continuation = action_continuation
        self.context_tools = context_tools
        self.read_only_tools = frozenset(read_only_tools)
        self.planning_tools = PLANNING | self.read_only_tools
        self.workspace = Path(workspace).resolve() if workspace else None
        self.context_window = context_window
        self.xml_tools = xml_tools
        self.auto_compaction = auto_compaction
        self.context_providers = context_providers
        self.read_workers = max(1, min(8, read_workers))
        self.session_id = uuid.uuid4().hex
        self.last_context = None
        self._initial_tools = list(tools)
        self._initial_handlers = dict(tool_handlers)
        self._event_lock = threading.RLock()
        self._event_seq = 0
        self._step_id = None
        self._budget_reason = None
        self._run_deadline = None
        self._rounds_without_todo = 0
        self._interrupt_flag = threading.Event()  # 中断信号
        self._cancel_lock = threading.RLock()
        self._cancel_token = CancellationToken()
        self._current_run_id: Optional[str] = None
        self._state = "idle"  # idle | thinking | executing_tool

    def _emit(self, event: Dict):
        with self._event_lock:
            if self._trial:
                self._trial.observe(event)
            self._event_seq += 1
            envelope = dict(schema_version=1, event_id=uuid.uuid4().hex, seq=self._event_seq,
                            session_id=self.session_id, agent_id="lead", step_id=self._step_id,
                            workspace_id=digest(str(self.workspace))[:16],
                            run_id=self._current_run_id, ts=time.time())
            self._publish({**envelope, **event})

    def _publish(self, event):
        event_type = event.get("type", "unknown")
        try:
            line = json.dumps(event, ensure_ascii=False)
        except Exception:
            line = str(event)
        if event_type == "chunk":
            print(f"AGENT_CHUNK: {line}")
        else:
            print(f"AGENT_EVENT: {line}")
        if self.event_callback:
            try:
                self.event_callback(event)
            except Exception:
                pass

    def _check_interrupt(self):
        if self._interrupt_flag.is_set():
            raise AgentInterrupted("执行被用户中断")
        if self._budget_exhausted():
            raise RunBudgetExceeded(self._budget_reason)

    def _budget_exhausted(self):
        if self._run_deadline is not None and time.monotonic() >= self._run_deadline:
            self._budget_reason = self._budget_reason or "max_seconds"
        return self._budget_reason is not None

    def interrupt(self):
        """外部调用：发起中断请求"""
        with self._cancel_lock:
            if self._current_run_id is None:
                return False
            self._interrupt_flag.set()
            run_id = self._current_run_id
            active = self._state != "idle"
            if active:
                self._state = "cancelling"
                self._emit({
                    "type": "agent_state", "state": "cancelling",
                    "run_id": run_id, "ts": time.time(),
                })
            self._cancel_token.cancel()
            return True

    def prepare_run(self, run_id: Optional[str] = None) -> str:
        """Publish a fresh run cancellation scope before its thread starts."""
        prepared_id = run_id or str(uuid.uuid4())
        with self._cancel_lock:
            if self._current_run_id == prepared_id:
                return prepared_id
            if self._current_run_id is not None:
                raise RuntimeError("Another run is already active")
            self._cancel_token = CancellationToken()
            self._interrupt_flag.clear()
            self._budget_reason = None
            self._run_deadline = None
            self._current_run_id = prepared_id
        return prepared_id

    def release_run(self, run_id: str) -> bool:
        """Release only the matching prepared or finished run."""
        with self._cancel_lock:
            if self._current_run_id != run_id:
                return False
            self._state = "idle"
            self._current_run_id = None
            self._run_deadline = None
            return True

    def _load_tools(self, categories, **_):
        labels = list(dict.fromkeys(c.strip() for c in categories.split(",") if c.strip()))
        if not labels:
            return failed("invalid", "Specify at least one category")
        additions, updates, unknown, loaded = [], {}, [], []
        existing = {t["name"]: t for t in self.tools}
        for label in labels:
            tools, handlers = self.tool_loader([label])
            if not tools:
                unknown.append(label)
                continue
            for tool in tools:
                name = tool["name"]
                if name in existing and existing[name] != tool:
                    return failed("invalid", f"Tool name conflict: {name}")
                if name in existing:
                    loaded.append(name)
                elif name in handlers:
                    additions.append(tool)
                    updates[name] = handlers[name]
                    existing[name] = tool
                else:
                    unknown.append(name)
        if unknown:
            return failed("unavailable", "Unknown or unavailable: " + ", ".join(unknown))
        self.tools.extend(additions)
        self.tool_handlers.update(updates)
        return f"Loaded for next step: {list(updates)}. Already loaded: {loaded}"

    def _step(self, allowed=None):
        definitions = self._trial.prioritize(self.tools) if self._trial else self.tools
        return ToolStep(definitions, self.tool_handlers, allowed=allowed,
                        current=lambda: (self.tools, self.tool_handlers))

    @staticmethod
    def _tool_output(output):
        if isinstance(output, ToolResult):
            return output.model_content(), str(output), output.event_fields()
        text = str(output)
        is_error = text.lstrip().startswith(("Error:", "Failed ", "Unknown tool:"))
        return text, text, {"is_error": is_error}

    def _record_tool_result(self, results: list, block, output, *, purpose=None):
        content, visible, fields = self._tool_output(output)
        results.append({
            "type": "tool_result", "tool_use_id": block.id,
            "content": content, "is_error": fields["is_error"],
        })
        self._emit({
            "type": "tool_result", "name": block.name, "tool_name": block.name,
            "output": visible[:2000], **fields, "tool_use_id": block.id,
            **({"purpose": purpose} if purpose else {}),
            "run_id": self._current_run_id, "ts": time.time(),
        })

    def _load_context(self, messages: list) -> int:
        """Fetch explicit user-linked context through the normal tool event format."""
        if not self.context_tools or not messages or messages[-1].get("role") != "user":
            return 0
        calls = self.context_tools(messages[-1].get("content", ""))
        count = 0
        for call in calls:
            if self._interrupt_flag.is_set() or self._budget_exhausted():
                break
            if count >= self.limits.max_tool_calls:
                self._budget_reason = "max_tool_calls"
                break
            name = call["name"]
            if name not in self.read_only_tools or name not in self.tool_handlers:
                raise ValueError(f"Context tool is not registered as read-only: {name}")
            block = ToolUseBlock(type="tool_use", id=f"context_{uuid.uuid4().hex[:12]}",
                                 name=name, input=call["input"])
            messages.append({"role": "assistant", "content": [block]})
            self._state = "executing_tool"
            output = self.executor.execute(self._step(self.read_only_tools), block, "context")
            results = []
            self._record_tool_result(results, block, output, purpose="context")
            messages.append({"role": "user", "content": results})
            count += 1
        return count

    @property
    def state(self) -> str:
        return self._state

    @property
    def current_run_id(self) -> Optional[str]:
        return self._current_run_id

    def run(self, messages: list, run_id: Optional[str] = None, plan_mode: bool = False,
            load_context: bool = True, session_id=None, resume_plan=None) -> str:
        """
        运行主循环。
        run_id: 本次运行的唯一标识，用于前端跟踪与中断控制；若不传则自动生成。
        plan_mode: 是否为 plan 模式（先生成计划，暂停等待用户确认）
        返回最终文本响应（供同步场景使用）。
        """
        run_id = self.prepare_run(run_id)
        self.session_id = session_id or self.session_id
        self.last_context = None
        self.journal_seq = None
        self._step_id = None
        if self.tool_loader:
            self.tools = list(self._initial_tools)
            self.tool_handlers = dict(self._initial_handlers)
            self.tool_handlers["load_tools"] = self._load_tools
        if any(t["name"] == "choices" for t in self.tools):
            self.tool_handlers["choices"] = lambda **kw: "Options presented to user"
        self._state = "thinking"
        final_text = ""
        plan_text = ""        # Accumulate all assistant text in plan mode
        plan_todo_used = False  # Only fire plan_proposed after TodoWrite was used
        request_system = self.system + "\n\n" + response_language_instructions(messages)
        content = messages[-1].get("content", "") if messages else ""
        goal = content if isinstance(content, str) else "\n".join(
            item["text"] for item in content if isinstance(item, dict) and item.get("type") == "text")
        intent = planning.intent(goal)
        preview, readonly, required = intent if self.adaptive_planning else (False, False, False)
        plan_mode = plan_mode or preview
        trial = None
        skip_learning = resume_plan.get("readonly") if resume_plan else plan_mode or any(intent[:2])
        if self.evolution and not skip_learning:
            try:
                trial = self.evolution.begin((resume_plan or {}).get("goal", goal), resumed=bool(resume_plan))
            except Exception as exc:
                self._emit({"type": "evolution_error", "reason": type(exc).__name__})
        self._trial = trial
        if trial:
            if trial.policy == "plan":
                required = True
            elif trial.policy == "search":
                request_system += ("\nLocate evidence before edits. Use a symbol lookup for known names, "
                                   "semantic search if available for behavior, or grep for exact text. "
                                   "After a miss change the query or search method.")
        require_plan = self.adaptive_planning and (required or plan_mode)
        self.readonly_run = (resume_plan or {}).get("readonly", readonly)
        self.current_plan = None
        proposed = []
        if self.adaptive_planning:
            request_system += planning.PROMPT
            if not self.verification_command or readonly:
                request_system += "\nNo verification command configured. Do not request checks of kind test."
            if require_plan:
                request_system += "\nSubmit a structured plan with submit_plan before executing. Do not use TodoWrite."
            if readonly:
                request_system += "\nRead only. No writes, including delegated edits."

            def submit(nodes, **_):
                try:
                    planning.validate({"nodes": nodes}, self.workspace, readonly=readonly,
                                      command=self.verification_command)
                except ValueError as exc:
                    return failed("invalid", str(exc))
                proposed.append(planning.create(goal, nodes, readonly, self.verification_command, plan_mode))
                return "Plan registered for independent verification."
            self.tool_handlers["submit_plan"] = submit
        language_reminder = response_language_reminder(messages)
        language = request_language(messages)
        continuation_attempts = 0
        pending_continuation = None
        prior = (resume_plan or {}).get("costs", {})
        rounds, tokens_used = prior.get("rounds", 0), prior.get("tokens", 0)
        tool_calls = repair_attempts = 0
        outcome, stop_reason = "completed", "end_turn"
        started = time.monotonic()
        deadline = started + max(0, self.limits.max_seconds - prior.get("seconds", 0))
        self._run_deadline = deadline
        run_token = self._cancel_token

        def expire():
            with self._cancel_lock:
                if self._current_run_id != run_id:
                    return
                self._budget_reason = "max_seconds"
            run_token.cancel()

        timer = threading.Timer(max(0, deadline - started), expire)
        timer.daemon = True
        timer.start()

        self._emit({
            "type": "run_start",
            "run_id": self._current_run_id,
            "ts": time.time(),
        })

        usage_lock = threading.RLock()

        def record_usage(usage, source="model"):
            with usage_lock:
                _charge(usage, source)

        def _charge(usage, source):
            nonlocal tokens_used
            if not usage:
                return
            input_tokens = sum(getattr(usage, key, 0) or 0 for key in (
                "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            output_tokens = getattr(usage, "output_tokens", 0)
            tokens_used += input_tokens + output_tokens
            if source == "model" and self.last_context:
                self.last_context.update(actual_input_tokens=input_tokens, actual_output_tokens=output_tokens)
            self._emit({
                "type": "usage", "estimated": getattr(usage, "estimated", False) is True, "source": source, "input_tokens": input_tokens, "output_tokens": output_tokens,
                "run_id": self._current_run_id, "ts": time.time(),
            })
            if tokens_used >= self.limits.max_tokens:
                self._budget_reason = "max_tokens"
                self._emit({
                    "type": "token_budget", "stage": "after_response", "round": rounds,
                    "used_tokens": tokens_used, "limit_tokens": self.limits.max_tokens,
                })

        def remaining():
            return self.limits.max_tokens - tokens_used

        def summarize_history(kind):
            applied = builder.compact(auto_compact, self.client, self.model,
                                      min(remaining(), self.context_window),
                                      lambda u: record_usage(u, "summary"), self._emit, kind)
            self._check_interrupt()
            return applied

        def run_graph(state, resuming):
            nonlocal rounds, repair_attempts
            if not self.adaptive_planning:
                raise ValueError("当前入口不允许执行任务计划")
            if resuming:
                if not store or store.latest_plan() != state:
                    raise ValueError("本会话的计划已更新，请重新核对")
                if state["status"] not in {"pending", "blocked", "running"}:
                    raise ValueError("计划已结束")
                if state["command"] != (None if state["readonly"] else self.verification_command):
                    raise ValueError("验收命令已变化，请重新规划")
                planning.validate({"nodes": state["nodes"]}, self.workspace,
                                  readonly=state["readonly"], command=state["command"])
                state["status"] = "running"
                state["running"] = []
            state.setdefault("origin_run", run_id)
            self.current_plan = state
            scope = self._step(self.planning_tools if state["readonly"] else None)
            self._step_id = scope.id
            requests = Requests(self.client, self.model, self.executor, self.limits.max_rounds - rounds)
            graph = Orchestrator(state, self.workspace, scope, self.executor, requests,
                workers=self.plan_workers, parallel_writes=self.parallel_writes,
                max_repairs=self.limits.max_repair_attempts, max_replans=self.max_replans,
                costs=lambda: dict(rounds=rounds + requests.used, tokens=tokens_used, calls=self.executor.calls,
                                   seconds=prior.get("seconds", 0) + time.monotonic() - started))
            graph.record("plan_resumed" if resuming else "plan_created")
            try:
                if state["status"] == "running":
                    self._state = "executing_tool"
                    graph.run()
                self._check_interrupt()
            finally:
                rounds += requests.used
                repair_attempts = state["repairs"]
            view = planning.public(state)
            if state["status"] == "pending":
                self._emit({"type": "plan_proposed", "content": view["content"], "plan": view})
                text = view["content"]
                status, reason = "incomplete", "awaiting_plan_approval"
            elif state["status"] == "completed":
                text = state["reason"]
                status, reason = "completed", "plan_verified"
            else:
                pending = [n["node_id"] for n in state["nodes"] if n["node_id"] not in state["done"]]
                text = ("计划已暂停：" + state["reason"] + "\n已验收：" + ("、".join(state["done"]) or "无")
                        + "\n待验收：" + ("、".join(pending) or "整体验收")
                        + "\n核实后可在网页继续执行，或在命令行输入 /resume-plan。")
                status, reason = "incomplete", "plan_blocked"
            messages.append({"role": "assistant", "content": [TextBlock(type="text", text=text)]})
            self._emit({"type": "chunk", "text": text})
            return text, status, reason

        builder = store = None
        self.executor = None
        try:
            store = RuntimeStore(self.workspace, self.session_id, keep_open=True) if self.workspace else None
            if store and any(t["name"] == "read_artifact" for t in self.tools):
                self.tool_handlers["read_artifact"] = store.read_artifact
            self.executor = ToolExecutor(run=run_id, emit=self._emit, token=run_token,
                deadline=deadline, limit=self.limits.max_tool_calls, approve=self.approval_callback,
                store=store, readonly=self.read_only_tools, on_usage=record_usage, remaining=remaining, window=self.context_window)
            self.executor.calls = prior.get("calls", 0)
            if self.adaptive_planning:
                if store and not resume_plan:
                    store.append(run_id, "task_routed", {"route": "plan" if require_plan else "direct"})
                self._emit({"type": "task_routed", "route": "resume" if resume_plan else
                            "plan" if require_plan else "direct", "readonly": readonly})
            candidates = list(trial.facts) if trial else []
            if trial:
                self._emit(dict(type="evolution_applied", family=trial.family, policy=trial.policy,
                                epoch=trial.epoch, retrieved=len(candidates)))
            for provider in self.context_providers:
                try:
                    candidates.extend(provider(messages[-1]["content"]))
                except Exception as exc:
                    self._emit({"type": "provider_error", "reason": type(exc).__name__})
            builder = ContextBuilder(messages, store, run_id, candidates)
            if trial and trial.policy == "compact":
                builder.keep_results = 2
            if resume_plan:
                final_text, outcome, stop_reason = run_graph(resume_plan, True)
            elif load_context:
                tool_calls = self._load_context(messages)
            while not resume_plan:
                self._check_interrupt()
                if rounds >= self.limits.max_rounds:
                    raise RunBudgetExceeded("max_rounds")
                rounds += 1

                try:
                    notifs = self.bg.drain(self._current_run_id)
                except TypeError:  # compatibility with simple/custom managers
                    notifs = self.bg.drain()
                if notifs:
                    txt = "\n".join(f"[bg:{n['task_id']}] {n['status']}: {n['result']}" for n in notifs)
                    messages.append({"role": "user", "content": f"<background-results>\n{txt}\n</background-results>"})

                inbox = self.bus.read_inbox("lead")
                if inbox:
                    messages.append({"role": "user", "content": f"<inbox>{json.dumps(inbox, indent=2)}</inbox>"})

                self._check_interrupt()
                self._state = "thinking"
                self._emit({"type": "agent_state", "state": "thinking", "run_id": self._current_run_id, "ts": time.time()})

                step = self._step(self.planning_tools if (plan_mode or readonly or require_plan) else None)
                self._step_id = step.id
                api_tools = step.tools
                self._emit({"type": "step_prepared", "version": step.version,
                            "tools": list(step.schemas)})
                # Use streaming API — capture text + thinking in real-time, batched
                round_text = ""
                _batch_text = ""
                _batch_thinking = ""
                _last_flush = time.time()
                def _flush():
                    nonlocal _batch_text, _batch_thinking, _last_flush
                    if _batch_thinking:
                        self._emit({
                            "type": "thinking",
                            "text": _batch_thinking,
                            "run_id": self._current_run_id,
                            "ts": time.time(),
                        })
                        _batch_thinking = ""
                    if _batch_text:
                        self._emit({
                            "type": "chunk",
                            "text": _batch_text,
                            "run_id": self._current_run_id,
                            "ts": time.time(),
                        })
                        _batch_text = ""
                    _last_flush = time.time()

                reserve = min(8000, max(1, self.context_window // 4))
                margin = self.context_window // 50

                def build(aggressive=False):
                    return builder.build(request_system, api_tools, language_reminder,
                                         pending_continuation, aggressive=aggressive)

                def pressure(plan):
                    return plan["estimated_tokens"] > min(self.token_threshold,
                        self.context_window - reserve - margin, remaining() - reserve)

                system, request_messages, plan = build()
                if pressure(plan):
                    before = plan["estimated_tokens"]
                    builder.include_candidates = False
                    system, request_messages, plan = build(True)
                    if self.auto_compaction and pressure(plan) and summarize_history("auto-compact"):
                        system, request_messages, plan = build(True)
                    self._emit({"type": "context_reduced", "before_tokens": before,
                                "after_tokens": plan["estimated_tokens"]})
                pending_continuation = None
                estimated_input = plan["estimated_tokens"]
                available = self.context_window - margin - estimated_input
                output_budget = min(reserve, available, remaining() - estimated_input)
                plan.update(window_limit=self.context_window, run_remaining=remaining(),
                            output_budget=output_budget, margin=margin, step_id=step.id,
                            session_id=self.session_id)
                plan.update(model=self.model, tool_version=step.version, output_reserve=reserve)
                if store:
                    store.append(run_id, "context_plan", plan)
                self.last_context = plan
                self._emit({"type": "context_built", **plan})
                if output_budget < 1:
                    self._emit({
                        "type": "token_budget", "stage": "before_request", "round": rounds,
                        "remaining_tokens": remaining(), "estimated_input_tokens": estimated_input,
                    })
                    raise RunBudgetExceeded("context_window" if available < 1 else "max_tokens")
                self._emit({"type": "request_sent", "request_id": step.id})
                try:
                    request_client = self.client
                    if hasattr(request_client, "with_options"):
                        request_client = request_client.with_options(
                            timeout=max(0.01, deadline - time.monotonic()), max_retries=0,
                        )
                    self._check_interrupt()
                    with request_client.messages.stream(
                        model=self.model,
                        system=system,
                        messages=request_messages,
                        tools=api_tools,
                        max_tokens=output_budget,
                    ) as stream:
                        closer = self._cancel_token.register_closer(
                            getattr(stream, "close", lambda: None)
                        )
                        try:
                            self._check_interrupt()
                            for event in stream:
                                self._check_interrupt()
                                ev_type = getattr(event, 'type', None)
                                if ev_type == 'text':
                                    chunk = getattr(event, 'text', '')
                                    if chunk:
                                        round_text += chunk
                                        _batch_text += chunk
                                elif ev_type == 'thinking':
                                    chunk = getattr(event, 'thinking', '')
                                    if chunk:
                                        _batch_thinking += chunk
                                if _batch_thinking or _batch_text:
                                    total = len(_batch_thinking) + len(_batch_text)
                                    if total >= 20 or (time.time() - _last_flush) >= 0.08:
                                        _flush()
                            response = stream.get_final_message()
                        finally:
                            self._cancel_token.unregister_closer(closer)
                except Exception:
                    self._check_interrupt()
                    raise
                _flush()  # flush remaining

                if round_text:
                    final_text = round_text
                    if plan_mode:
                        plan_text = (plan_text + "\n\n" + round_text).strip() if plan_text else round_text
                messages.append({"role": "assistant", "content": response.content})
                self._check_interrupt()

                usage = getattr(response, "usage", None)
                if self.adaptive_planning and not usage:
                    from types import SimpleNamespace
                    usage = SimpleNamespace(input_tokens=estimated_input,
                                            output_tokens=estimate_tokens(response.content), estimated=True)
                record_usage(usage)

                self._emit({"type": "request_finished", "request_id": step.id, "estimated_tokens": estimated_input})
                content_types = [getattr(blk, 'type', 'unknown') for blk in response.content]
                native_tool_uses = [blk for blk in response.content if getattr(blk, 'type', None) == 'tool_use']

                known_names = set(step.schemas)

                if native_tool_uses:
                    # Native Anthropic tool use - normal handling below
                    tool_blocks = native_tool_uses
                elif self.xml_tools and round_text.strip().startswith("<") and "```" not in round_text:
                    # Fallback: parse XML-style tool calls from text (DeepSeek compatibility)
                    parsed = _parse_xml_tool_calls(round_text, known_names)
                    if parsed:
                        # Create synthetic tool_use-like blocks from parsed XML
                        tool_blocks = []
                        for p in parsed:
                            block_id = f"synth_{uuid.uuid4().hex[:12]}"
                            tool_blocks.append(_SyntheticToolUse(block_id, p['name'], p['input']))
                        messages[-1] = {"role": "assistant", "content": tool_blocks}
                    else:
                        tool_blocks = []
                else:
                    tool_blocks = []

                verification_round = False
                verification_result = None
                if (not tool_blocks and self.verification_command and not (plan_mode or readonly or require_plan)
                        and response.stop_reason == "end_turn" and not self._budget_reason):
                    verification_round = True
                    block = ToolUseBlock(
                        type="tool_use", id=f"verify_{uuid.uuid4().hex[:12]}",
                        name="bash", input={"command": self.verification_command},
                    )
                    messages[-1]["content"] = [*messages[-1]["content"], block]
                    tool_blocks = [block]

                if not tool_blocks:
                    self._check_interrupt()
                    if require_plan:
                        if continuation_attempts < 1:
                            continuation_attempts += 1
                            pending_continuation = "Use submit_plan with exact files and checks, or explain the blocker."
                            continue
                        outcome, stop_reason = "incomplete", "missing_plan"
                        break
                    if response.stop_reason not in {"end_turn", "tool_use"}:
                        outcome = "incomplete"
                        stop_reason = "model_output_limit" if response.stop_reason == "max_tokens" else "model_stopped"
                    if (self.action_continuation and not plan_mode and api_tools and response.stop_reason == "end_turn"
                            and needs_action_continuation(round_text)):
                        # For ambiguous user prose, preserve the language the
                        # assistant already chose for this round.
                        language = language or request_language([{"role": "user", "content": round_text}])
                        if continuation_attempts < 1:
                            continuation_attempts += 1
                            pending_continuation = continuation_prompt(language)
                            self._check_interrupt()
                            continue
                        notice = unfinished_notice(language)
                        outcome, stop_reason = "incomplete", "action_not_executed"
                        messages[-1]["content"] = [*response.content, TextBlock(type="text", text=notice)]
                        final_text = round_text + notice
                        self._emit({
                            "type": "chunk", "text": notice,
                            "run_id": self._current_run_id, "ts": time.time(),
                        })
                    # No tool calls - end of turn
                    if not round_text.strip():
                        outcome, stop_reason = "incomplete", "empty_response"
                        # 模型返回了空内容：给前端一个明确提示，避免"无反应"
                        fallback = "（模型未返回内容，请重试或换一种问法）"
                        self._emit({
                            "type": "chunk",
                            "text": fallback,
                            "run_id": self._current_run_id,
                            "ts": time.time(),
                        })
                        final_text = fallback
                    if plan_mode and plan_text.strip() and plan_todo_used:
                        self._emit({
                            "type": "plan_proposed",
                            "run_id": self._current_run_id,
                            "content": _strip_xml_tools(plan_text, known_names),
                            "ts": time.time(),
                        })
                    break

                results = []
                used_todo = False
                choices_used = False
                all_choices_options: list = []  # Accumulate options across choices blocks
                manual_compress = False
                plan_only = plan_mode  # True if we're in plan mode and this round only uses planning tools

                if len({b.id for b in tool_blocks}) != len(tool_blocks):
                    messages.pop()
                    raise ValueError("Duplicate tool call ID in response")
                builder.sync()
                self._state = "executing_tool"
                source = "verification" if verification_round else "agent"

                planning_batch = self.adaptive_planning and any(b.name == "submit_plan" for b in tool_blocks)

                halted = False

                def execute(block):
                    if halted:
                        return self.executor.execute(step, block, source, reject="Previous operation denied or unconfirmed")
                    reject = ("submit_plan must be the only tool in this round"
                              if planning_batch and len(tool_blocks) != 1 else None)
                    return self.executor.execute(step, block, source, reject=reject)

                workers = self.read_workers if self.executor.calls + len(tool_blocks) <= self.limits.max_tool_calls else 1
                outputs = ordered_batch(tool_blocks, execute, workers)
                for block, output in zip(tool_blocks, outputs):
                    if self.adaptive_planning and getattr(output, "status", None) in {"denied", "unknown"}:
                        halted = True
                    self._record_tool_result(results, block, output, purpose=source)
                    if verification_round and getattr(output, "status", None) not in {
                            "denied", "revoked", "unavailable", "unknown", "invalid"}:
                        verification_result = self._tool_output(output)[2]
                    if getattr(output, "is_error", False):
                        continue
                    if block.name == "compress":
                        manual_compress = True
                    if block.name == "choices":
                        all_choices_options.extend(_parse_choices_options(block.input.get("options", "")))
                        choices_used = True
                    if block.name == "TodoWrite":
                        used_todo = True
                        plan_todo_used = True
                tool_calls = self.executor.calls
                if self.executor.exhausted:
                    self._budget_reason = "max_tool_calls"

                if self.todo and hasattr(self.todo, 'has_open_items'):
                    self._rounds_without_todo = 0 if used_todo else self._rounds_without_todo + 1
                    if self.todo.has_open_items() and self._rounds_without_todo >= 3:
                        results.append({"type": "text", "text": "<reminder>Update your todos.</reminder>"})

                messages.append({"role": "user", "content": results})
                self._check_interrupt()

                if halted:
                    outcome, stop_reason = "incomplete", "operation_denied_or_unconfirmed"
                    break
                if proposed:
                    proposed[0]["repairs"] = repair_attempts
                    builder.sync()
                    self._emit({"type": "task_routed", "route": "plan", "readonly": readonly})
                    final_text, outcome, stop_reason = run_graph(proposed[0], False)
                    break
                if planning_batch:
                    require_plan = True
                if verification_round:
                    if verification_result is None:
                        outcome, stop_reason = "incomplete", "verification_not_executed"
                        break
                    verified = bool(verification_result) and (
                        verification_result.get("exit_code") == 0
                        and not verification_result.get("is_error")
                    )
                    self._emit({
                        "type": "verification", "state": "passed" if verified else "failed",
                        "command": self.verification_command, "attempt": repair_attempts,
                        "run_id": run_id, "ts": time.time(),
                    })
                    if verified:
                        stop_reason = "verification_passed"
                        break
                    if repair_attempts >= self.limits.max_repair_attempts:
                        outcome, stop_reason = "failed", "verification_failed"
                        self._emit({
                            "type": "system", "message": "验证未通过，已达到修复次数上限。",
                            "run_id": run_id, "ts": time.time(),
                        })
                        break
                    repair_attempts += 1
                    if self.adaptive_planning and repair_attempts > 1:
                        require_plan = True
                        pending_continuation = "Repeated verification failure. Plan a repair with submit_plan. Preserve existing edits."
                        continue
                    pending_continuation = (
                        f"Verification failed. Repair attempt {repair_attempts}/"
                        f"{self.limits.max_repair_attempts}. Diagnose the command result above, "
                        "make a minimal source fix, and preserve the tests. "
                        "Do not claim success; the controller will rerun verification."
                    )
                    continue

                # In plan mode: if TodoWrite was used and this round was planning-only
                if plan_only and not self.adaptive_planning and plan_text.strip() and plan_todo_used:
                    self._emit({
                        "type": "plan_proposed",
                        "run_id": self._current_run_id,
                        "content": _strip_xml_tools(plan_text, known_names),
                        "ts": time.time(),
                    })
                    break

                # In plan mode: if choices were used, emit all options and break to wait for user input
                if choices_used:
                    if all_choices_options:
                        self._emit({
                            "type": "options_presented",
                            "options": all_choices_options,
                            "run_id": self._current_run_id,
                            "ts": time.time(),
                        })
                    break

                if manual_compress:
                    summarize_history("manual-compact")
                    break

        except AgentInterrupted:
            outcome, stop_reason = "interrupted", "user_interrupt"
            self._cancel_token.cancel()
            self._emit({
                "type": "interrupted",
                "run_id": self._current_run_id,
                "ts": time.time(),
            })
        except RunBudgetExceeded as exc:
            outcome, stop_reason = "incomplete", str(exc)
            self._cancel_token.cancel()
            self._emit({
                "type": "system", "message": f"运行达到预算上限：{exc}，任务尚未完成。",
                "run_id": run_id, "ts": time.time(),
            })
        except Exception as e:
            outcome, stop_reason = "failed", "error"
            # 非中断异常：先发 error 事件，再由 finally 发 run_end
            self._cancel_token.cancel()
            import traceback
            traceback.print_exc()  # 完整堆栈进服务日志，便于排查
            self._emit({
                "type": "error",
                "message": str(e),
                "run_id": self._current_run_id,
                "ts": time.time(),
            })
        finally:
            if self.executor:
                self.executor.closed = True
                tool_calls = self.executor.calls
            timer.cancel()
            timer.join()
            # A deadline/provider error can arrive after publishing tool_use but
            # before its handlers run. Keep the next request's history valid.
            if messages and messages[-1].get("role") == "assistant":
                dangling = [block for block in messages[-1].get("content", [])
                            if getattr(block, "type", None) == "tool_use"]
                if dangling:
                    messages.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": block.id,
                         "content": f"Tool not completed: {stop_reason}", "is_error": True}
                        for block in dangling
                    ]})
            if builder:
                try:
                    builder.sync()
                    if store:
                        self.journal_seq = store.latest()
                except Exception as exc:
                    outcome, stop_reason = "failed", "persistence_error"
                    self._emit({"type": "error", "message": str(exc)})
            if store:
                store.close()
            self._trial = None
            if trial:
                try:
                    result = self.evolution.finish(trial, run_id, stop_reason, tokens_used,
                                                   self.current_plan is not None)
                    if result:
                        self._emit(dict(type="evolution_recorded", **result))
                except Exception as exc:
                    self._emit({"type": "evolution_error", "reason": type(exc).__name__})
            _final_run_id = run_id
            self.release_run(run_id)
            self._emit({
                "type": "run_end",
                "run_id": _final_run_id,
                "outcome": outcome, "stop_reason": stop_reason,
                "rounds": rounds, "tool_calls": tool_calls,
                "repair_attempts": repair_attempts,
                "ts": time.time(),
            })

        return final_text
