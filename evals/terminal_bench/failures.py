"""Write an evidence-based failure log alongside the benchmark report."""
import json
import re


def write_failure_log(job, trials):
    lines = []
    for path, row in trials:
        if row["status"] == "pass":
            continue
        result = json.loads(path.read_text())
        exception = result.get("exception_info") or {}
        stages = [
            ("容器启动", "environment_setup"),
            ("Agent 安装", "agent_setup"),
            ("Agent 执行", "agent_execution"),
            ("评分", "verifier"),
        ]
        stage = next((label for label, key in reversed(stages)
                      if (result.get(key) or {}).get("started_at")), "阶段未知")
        if result.get("verifier_result"):
            stage = "评分结束"
        lines.extend([
            f"题目：{row['task']}",
            f"尝试：{row['trial']}",
            f"执行进度：{stage} | 状态 {row['status']} | 得分 {row['reward']}",
        ])
        if exception:
            lines.append(f"Harbor 异常：{row['exception']} — {exception.get('exception_message') or '无异常详情'}")
        if row["outcome"] or row["stop_reason"]:
            lines.append(f"Agent 停止：{row['outcome']} / {row['stop_reason']} | 第 {row['rounds']} 轮")
        lines.extend(_tool_evidence(path.parent / "agent/metrics.jsonl"))
        lines.extend(_verifier_evidence(path.parent / "verifier/ctrf.json"))
        if not exception and row["reward"] is None:
            lines.append("评分原因：没有得分，现有结果未提供具体原因")
        lines.extend([f"原始结果：{path.relative_to(job)}", ""])
    log = job / "failures.log"
    log.write_text("\n".join(lines).rstrip() + "\n" if lines else "没有失败或未评分的尝试。\n",
                   encoding="utf-8")
    return log


def _tool_evidence(path):
    if not path.is_file():
        return []
    last_tool = None
    failures = {}
    for line in path.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "tool_start":
            last_tool = event.get("name")
        if event.get("type") == "tool_result" and event.get("is_error"):
            name = event.get("name") or event.get("tool_name") or "未知工具"
            output = str(event.get("output") or "").strip()
            detail = output.splitlines()[-1][:300] if output else "无错误详情"
            failures[(name, detail)] = None
    lines = [f"最后发起的工具：{last_tool}"] if last_tool else []
    lines.extend(f"工具报错：{name} — {detail}" for name, detail in list(failures)[-4:])
    if lines:
        lines.append("工具记录：agent/metrics.jsonl")
    return lines


def _verifier_evidence(path):
    if not path.is_file():
        return ["评分详情：未找到 CTRF 测试报告"]
    try:
        tests = json.loads(path.read_text())["results"]["tests"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return ["评分详情：无法读取 CTRF 测试报告"]
    failed = [test for test in tests if test.get("status") in {"failed", "error"}]
    if not failed:
        return []
    lines = [f"评分测试失败数：{len(failed)}"]
    seen = set()
    for test in failed:
        trace = test.get("trace") or ""
        errors = re.findall(r"^E\s+(.+)$", trace, re.MULTILINE)
        reason = (errors[-1] if errors else test.get("message") or "评分器未提供错误详情")[:500]
        if reason in seen:
            continue
        seen.add(reason)
        lines.append(f"评分失败：{test.get('name', '未知测试')} — {reason}")
        if len(seen) == 3:
            break
    lines.append("评分记录：verifier/ctrf.json")
    return lines
