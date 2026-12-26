import time
from components.compactor import microcompact
from core.tool_runtime import ToolExecutor, ToolStep, PARALLEL_READS
from tools.base import BASE_TOOLS
from anthropic import Anthropic
from components.command_runner import CancellationToken, ToolResult
from tools.base import BASE_HANDLERS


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
    sub_msgs = [{"role": "user", "content": prompt}]
    for _ in range(30):
        if runtime.cancelled() or runtime.exhausted:
            return _cancelled_result()
        step = ToolStep(definitions, handlers, allowed=allowed,
                        current=parent_step._current if parent_step else None)
        request = dict(model=model, messages=microcompact(sub_msgs), tools=step.tools)
        budget = runtime.request_budget(request)
        if budget < 1:
            return ToolResult("Error: child context or token budget exhausted", is_error=True)
        resp = _request(client, token, max_tokens=budget, **request)
        if resp is None or runtime.cancelled():
            return _cancelled_result()
        if runtime.on_usage:
            runtime.on_usage(getattr(resp, "usage", None), "subagent")
        sub_msgs.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            return "".join(b.text for b in resp.content if hasattr(b, "text")) or "(no summary)"
        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            out = runtime.execute(step, block, "subagent", "child", parent_call)
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": out.model_content(), "is_error": out.is_error})
        sub_msgs.append({"role": "user", "content": results})
    return ToolResult("Error: subagent round budget exhausted", is_error=True)


TASK_TOOL = {"name": "task", "description": "Delegate read-only project exploration.",
             "input_schema": {"type": "object", "properties": {"prompt": {"type": "string"}},
                              "required": ["prompt"], "additionalProperties": False}}


def delegate(client, model):
    def invoke(prompt, **internal):
        return run_subagent(client, model, prompt, "Explore", internal["_cancel_token"],
                            internal["_executor"], internal["_parent_step"], internal["_parent_call"])
    return invoke
