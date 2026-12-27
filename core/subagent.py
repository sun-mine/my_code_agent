import time

from anthropic import Anthropic
from jsonschema import Draft202012Validator

from components.command_runner import CancellationToken, ToolResult
from components.compactor import microcompact
from core.tool_runtime import PARALLEL_READS, ToolExecutor, ToolStep
from core.verification import Blocked
from tools.base import BASE_HANDLERS, BASE_TOOLS


def _cancelled_result():
    return ToolResult("Error: Subagent cancelled", is_error=True, cancelled=True)


def _request(client, token, **kwargs):
    try:
        with client.messages.stream(**kwargs) as stream:
            closer = token.register_closer(getattr(stream, "close", lambda: None))
            try:
                if token.is_cancelled:
                    return None
                for _ in stream:
                    if token.is_cancelled:
                        return None
                return stream.get_final_message()
            finally:
                token.unregister_closer(closer)
    except Exception:
        if token.is_cancelled:
            return None
        raise


def run_session(prompt, runtime, request_turn, make_step, *, rounds, terminal=None,
                agent_id="child", parent_call=None, trace=None):
    """One isolated conversation. Only make_step supplies executable capabilities."""
    messages = [{"role": "user", "content": prompt}]
    for _ in range(rounds):
        if runtime.cancelled() or runtime.exhausted:
            if terminal:
                raise Blocked("运行已取消或工具预算已耗尽")
            return _cancelled_result()
        step = make_step()
        tools = [terminal, *step.tools] if terminal else step.tools
        resp = request_turn(microcompact(messages), tools)
        if isinstance(resp, ToolResult):
            return resp
        calls = [b for b in resp.content if b.type == "tool_use"]
        if terminal:
            name = terminal["name"]
            if len(calls) == 1 and calls[0].name == name:
                result = calls[0].input
                error = next(Draft202012Validator(terminal["input_schema"]).iter_errors(result), None)
                if error:
                    raise Blocked(f"无效的模型结果 {error.json_path}")
                return result
            if not calls or any(b.name == name for b in calls):
                raise Blocked(f"必须单独提交 {name} 结构化结果")
            if any(b.name not in step.schemas for b in calls):
                raise Blocked(f"未授权的工具请求，预期 {name} 或已声明的只读工具")
        elif resp.stop_reason != "tool_use":
            return "".join(b.text for b in resp.content if hasattr(b, "text")) or "(no summary)"

        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in calls:
            out = runtime.execute(step, block, "worker" if terminal else "subagent",
                                  agent_id, parent_call, trace=trace)
            if terminal and out.is_error:
                raise Blocked(f"节点工具 {block.name} 调用失败：{str(out)[:180]}")
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": out.model_content(), "is_error": out.is_error})
        messages.append({"role": "user", "content": results})
    if terminal:
        raise Blocked(f"子任务已达到 {rounds} 轮上限")
    return ToolResult("Error: subagent round budget exhausted", is_error=True)


def run_subagent(
    client: Anthropic,
    model: str,
    prompt: str,
    agent_type: str = "Explore",
    cancellation_token: CancellationToken = None,
    executor=None, parent_step=None, parent_call=None,
) -> str:
    token = cancellation_token or CancellationToken()
    allowed = set(PARALLEL_READS)
    if agent_type != "Explore":
        allowed.update(("write_file", "edit_file", "bash"))
    if parent_step is not None:
        allowed.intersection_update(parent_step.schemas)
        definitions = parent_step.tools
        handlers = parent_step.bindings
    else:
        definitions = BASE_TOOLS
        handlers = BASE_HANDLERS
    runtime = executor or ToolExecutor(run="standalone", emit=lambda _: None, token=token,
                                       deadline=time.monotonic()+600, limit=100)

    def make_step():
        return ToolStep(definitions, handlers, allowed=allowed,
                        current=parent_step._current if parent_step else None)

    def request_turn(messages, tools):
        request = dict(model=model, messages=messages, tools=tools)
        budget = runtime.request_budget(request)
        if budget < 1:
            return ToolResult("Error: child context or token budget exhausted", is_error=True)
        resp = _request(client, token, max_tokens=budget, **request)
        if resp is None or runtime.cancelled():
            return _cancelled_result()
        if runtime.on_usage:
            runtime.on_usage(getattr(resp, "usage", None), "subagent")
        return resp

    return run_session(prompt, runtime, request_turn, make_step, rounds=30, parent_call=parent_call)


TASK_TOOL = {"name": "task", "description": "Delegate read-only project exploration.",
             "input_schema": {"type": "object", "properties": {"prompt": {"type": "string"}},
                              "required": ["prompt"], "additionalProperties": False}}


def delegate(client, model):
    def invoke(prompt, **internal):
        return run_subagent(client, model, prompt, "Explore", internal["_cancel_token"],
                            internal["_executor"], internal["_parent_step"], internal["_parent_call"])
    return invoke
