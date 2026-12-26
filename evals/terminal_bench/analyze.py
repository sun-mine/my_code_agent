"""Local diagnostic reports. Harbor result.json remains authoritative."""
import csv
import json
from collections import defaultdict
from html import escape
from math import comb
from statistics import mean

from .failures import write_failure_log


def trial(path):
    result = json.loads(path.read_text())
    agent = result.get("agent_result") or {}
    metrics = agent.get("metadata") or {}
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    reward = rewards.get("reward")
    exceptions = [result.get("exception_info"), *[
        step.get("exception_info") for step in result.get("step_results") or []]]
    error = next((exc.get("exception_type", "TrialError") for exc in exceptions if exc), None)
    valid = result.get("reward_valid") is True
    status = "error" if error else "unscored" if reward is None or not valid else "pass" if reward == 1 else "fail"
    custom = {}
    sidecar = path.parent / "verifier" / "custom-grading.json"
    if sidecar.is_file() and not sidecar.is_symlink():
        try:
            data = json.loads(sidecar.read_text())
            if isinstance(data, dict):
                custom = {key: data.get(key) for key in (
                    "category", "split", "checks_passed", "checks_total", "check_log_instrumented",
                    "check_log_error", "check_log_error_then_ok")}
        except (OSError, ValueError):
            pass
    return {"task": result["task_name"], "trial": path.parent.name, "status": status,
            "reward": reward, "exception": error, "cost_usd": agent.get("cost_usd"),
            "input_tokens": agent.get("n_input_tokens"), "output_tokens": agent.get("n_output_tokens"),
            **{k: metrics.get(k) for k in ("profile", "model", "seconds", "outcome", "stop_reason",
               "rounds", "llm_calls", "tool_calls", "tool_errors", "subagents",
               "compactions", "repeated_commands", "repair_attempts", "proposed", "executed",
               "resolved", "denied", "invalid", "execution_errors", "offloaded", "artifact_reads",
               "repeated_reads", "tool_definition_estimate", "request_estimate")},
            **{key: custom.get(key) for key in (
                "category", "split", "checks_passed", "checks_total", "check_log_instrumented",
                "check_log_error", "check_log_error_then_ok")}}


def summarize(rows):
    tasks = defaultdict(list)
    for row in rows:
        tasks[row["task"]].append(row["status"])
    scores = {}
    for k in (1, 3):
        values = []
        for statuses in tasks.values():
            n = len(statuses)
            if n < k or any(s not in ("pass", "fail") for s in statuses):
                break
            values.append(1 - comb(statuses.count("fail"), k) / comb(n, k))
        scores[f"pass@{k}"] = round(mean(values), 6) if values and len(values) == len(tasks) else None
    passed = sum(r["status"] == "pass" for r in rows)
    costs = [r["cost_usd"] for r in rows]
    times = [r["seconds"] for r in rows if r["seconds"] is not None]
    log_errors = sum(r.get("check_log_error") is True for r in rows)
    log_sequences = sum(r.get("check_log_error_then_ok") is True for r in rows)
    categories = {}
    for category in sorted({r["category"] for r in rows if r.get("category")}):
        group = [r for r in rows if r.get("category") == category]
        categories[category] = {"trials": len(group), **{
            status: sum(r["status"] == status for r in group)
            for status in ("pass", "fail", "error", "unscored")}}
    return dict(tasks=len(tasks), trials=len(rows), passed=passed,
                failed=sum(r["status"] == "fail" for r in rows),
                errors=sum(r["status"] == "error" for r in rows),
                unscored=sum(r["status"] == "unscored" for r in rows),
                mean_agent_seconds=round(mean(times), 3) if times else None,
                cost_per_success_usd=sum(costs)/passed if passed and None not in costs else None,
                diagnostic_check_log_errors=log_errors,
                diagnostic_check_log_error_then_ok=log_sequences,
                by_category=categories,
                **scores)


def report(job):
    trials = [(path, trial(path)) for path in sorted(job.glob("*/result.json"))]
    rows = [row for _, row in trials]
    if not rows:
        raise ValueError(f"No Harbor trial results under {job}")
    summary = summarize(rows)
    (job / "report.json").write_text(json.dumps(dict(summary=summary, trials=rows), indent=2))
    with (job / "report.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                             else v for k, v in row.items()})
    title = ("自建 Agent 评测" if "-custom-" in job.name else "Terminal-Bench") + " · " + job.name
    stats = " · ".join(f"{k}={v if v is not None else 'N/A'}" for k, v in summary.items() if k != "by_category")
    columns = ["task", "category", "split", "status", "reward", "exception", "seconds",
               "input_tokens", "output_tokens", "tool_calls", "check_log_error", "check_log_error_then_ok"]
    table = [columns, *[[str(row[k]) if row[k] is not None else "—" for k in columns] for row in rows]]
    md = ["# " + title, "", stats, ""]
    html = ['<!doctype html><meta charset="utf-8"><style>body{font:16px system-ui;margin:4%}'
            'td{padding:8px;border-bottom:1px solid #ddd}tr:first-child{background:#15374b;color:white}'
            '</style>', f"<h1>{escape(title)}</h1><p>{escape(stats)}</p><table>"]
    for i, cells in enumerate(table):
        md.append("| " + " | ".join(escape(c).replace("|", "&#124;") for c in cells) + " |")
        if not i:
            md.append("|" + "---|" * len(columns))
        html.append("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>")
    if summary["by_category"]:
        md += ["", "## 能力分类", "", "| 类别 | 尝试 | 通过 | 失败 | 异常 | 未评分 |",
               "|---|---:|---:|---:|---:|---:|"]
        html.append("</table><h2>能力分类</h2><table>")
        for category, counts in summary["by_category"].items():
            cells = [category, *[str(counts[k]) for k in ("trials", "pass", "fail", "error", "unscored")]]
            md.append("| " + " | ".join(escape(c).replace("|", "&#124;") for c in cells) + " |")
            html.append("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>")
    (job / "终端编程任务评测报告.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (job / "report.html").write_text("\n".join(html) + "</table>")
    failure_log = write_failure_log(job, trials)
    print(stats, job / "report.html", failure_log, sep="\n")
    return summary
