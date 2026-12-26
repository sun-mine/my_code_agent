"""聊天、计划执行、中断与工具审批路由。"""
from flask import Blueprint, request

import api_server
from api.agent_core import _require_agent
from api.session_helpers import _ok, _err, _chat_content
from api.run_lifecycle import _start_run, interrupt_owned_run

chat_bp = Blueprint("chat", __name__)


@chat_bp.route("/api/chat", methods=["POST"])
def chat():
    r = _require_agent()
    if r:
        return r
    data = request.get_json(force=True)
    try:
        message, title = _chat_content(data.get("message"))
    except ValueError as exc:
        return _err(exc)
    new_mode = data.get("mode", "auto")
    result, error, status = _start_run(
        data.get("session_id"),
        message,
        new_mode,
        plan_mode=(new_mode == "plan"),
        title_message=title,
        request_id=data.get("request_id"),
    )
    if error:
        return _err(error, status)
    return _ok(result)


@chat_bp.route("/api/plan/execute", methods=["POST"])
def plan_execute():
    """Only accept a reference to a saved revision. Legacy text can request a draft."""
    r = _require_agent()
    if r:
        return r
    data = request.get_json(force=True)
    if not isinstance(data, dict):
        return _err("plan object required")
    if "plan_id" not in data:
        draft = data.get("plan_content")
        if not isinstance(draft, str) or not draft.strip():
            return _err("plan_id required")
        result, error, status = _start_run(
            data.get("session_id"), "请评估以下草稿，只生成计划。\n" + draft, "plan",
            plan_mode=True, prefetch_context=False)
        action = "draft"
    else:
        if (not all(isinstance(data.get(k), str) and data[k].strip()
                    for k in ("session_id", "request_id", "plan_id", "plan_hash"))
                or type(data.get("revision")) is not int):
            return _err("请提交会话、请求编号和完整的计划版本")
        ref = {k: data[k] for k in ("plan_id", "revision", "plan_hash")}
        result, error, status = _start_run(
            data["session_id"], f"批准并继续执行第 {ref['revision']} 版计划。", "auto",
            plan_mode=False, prefetch_context=False, request_id=data["request_id"], plan_ref=ref)
        action = "executing"
    if error:
        return _err(error, status)
    result["status"] = action
    return _ok(result)


@chat_bp.route("/api/chat/interrupt", methods=["POST"])
def interrupt_chat():
    r = _require_agent()
    if r:
        return r
    data = request.get_json(silent=True) or {}
    if not data.get("session_id") or not data.get("run_id"):
        return _err("session_id and run_id required")
    with api_server._lock:
        context = api_server._running_ctx
        if context is None:
            return _err("agent is not running", 409)
        requested_session = data.get("session_id")
        requested_run = data.get("run_id")
        if requested_session and requested_session != context.session_id:
            return _err("session does not own the running agent", 409)
        if requested_run and requested_run != context.run_id:
            return _err("run does not match the running agent", 409)
        if not interrupt_owned_run(context):
            return _err("agent run is already finishing", 409)
        return _ok({
            "interrupt_requested": True,
            "status": "cancelling",
            "session_id": context.session_id,
            "run_id": context.run_id,
        })


@chat_bp.route("/api/chat/tool_approve", methods=["POST"])
def tool_approve():
    """批准或拒绝一个工具调用"""
    data = request.get_json(force=True)
    tool_use_id = (data.get("tool_use_id") or "").strip()
    approved = data.get("approved") is True
    if not tool_use_id:
        return _err("tool_use_id required")
    with api_server._approval_lock:
        entry = api_server._pending_approvals.get(tool_use_id)
    if entry:
        requested_session = data.get("session_id")
        requested_run = data.get("run_id")
        if requested_session and requested_session != entry["session_id"]:
            return _err("session does not own this approval", 409)
        if requested_run and requested_run != entry["run_id"]:
            return _err("run does not own this approval", 409)
        event, result = entry["event"], entry["result"]
        result[0] = approved
        event.set()
        return _ok({
            "tool_use_id": tool_use_id,
            "approved": approved,
            "session_id": entry["session_id"],
            "run_id": entry["run_id"],
        })
    return _err("no pending approval found", 404)
