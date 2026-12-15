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
    error = (result.get("exception_info") or {}).get("exception_type")
    status = "error" if error else "unscored" if reward is None else "pass" if reward == 1 else "fail"
    return {"task": result["task_name"], "trial": path.parent.name, "status": status,
            "reward": reward, "exception": error, "cost_usd": agent.get("cost_usd"),
            "input_tokens": agent.get("n_input_tokens"), "output_tokens": agent.get("n_output_tokens"),
            **{k: metrics.get(k) for k in ("profile", "model", "seconds", "outcome", "stop_reason",
               "rounds", "llm_calls", "tool_calls", "tool_errors", "subagents",
               "compactions", "repeated_commands", "repair_attempts")}}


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
    return dict(tasks=len(tasks), trials=len(rows), passed=passed,
                failed=sum(r["status"] == "fail" for r in rows),
                errors=sum(r["status"] == "error" for r in rows),
                unscored=sum(r["status"] == "unscored" for r in rows),
                mean_agent_seconds=round(mean(times), 3) if times else None,
                cost_per_success_usd=sum(costs)/passed if passed and None not in costs else None,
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
    title = "Terminal-Bench · " + job.name
    stats = " · ".join(f"{k}={v if v is not None else 'N/A'}" for k, v in summary.items())
    columns = ["task", "status", "reward", "exception", "seconds", "input_tokens", "output_tokens", "tool_calls"]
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
    (job / "report.md").write_text("\n".join(md) + "\n")
    (job / "report.html").write_text("\n".join(html) + "</table>")
    failure_log = write_failure_log(job, trials)
    print(stats, job / "report.html", failure_log, sep="\n")
    return summary
