"""Run the frozen 20-task suite. Defaults to the development split."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid
from urllib.parse import urlsplit

from .build import HERE, build, registry


def select(data, split, names):
    tasks = [t for t in data["tasks"] if split == "all" or t["split"] == split]
    if names:
        requested = set(names)
        missing = requested - {t["id"] for t in tasks}
        if missing:
            raise ValueError(f"tasks absent from selected split: {', '.join(sorted(missing))}")
        tasks = [t for t in tasks if t["id"] in requested]
    return tasks


def command(args, tasks):
    result = [args.action, "--path", str(HERE / "tasks")]
    for task in tasks:
        result.extend(["--task", task["id"]])
    if args.action == "oracle":
        result.extend(["--concurrency", str(args.concurrency)])
    if args.action == "run":
        result.extend(["--config", str(HERE / "config.yaml"), "--mode", "full",
                       "--profile", args.profile, "--attempts", str(args.attempts),
                       "--concurrency", str(args.concurrency), "--max-tokens", str(args.max_tokens)])
        if args.model:
            result.extend(["--model", args.model])
    if args.dry_run:
        result.append("--dry-run")
    return result


def provenance(args, lock, tasks, argv):
    from components.config import Config, PROJECT_ROOT, load_environment
    sources = [PROJECT_ROOT / "agent_cli.py", PROJECT_ROOT / "evals/terminal_bench/adapter.py",
               PROJECT_ROOT / "evals/terminal_bench/metrics.py"]
    for folder in ("core", "components", "tools"):
        sources.extend((PROJECT_ROOT / folder).rglob("*.py"))
    result = {"created_at_utc": datetime.now(timezone.utc).isoformat(),
              "suite": lock["name"], "version": lock["version"],
              "manifest_sha256": lock["manifest_sha256"], "split": args.split,
              "tasks": tasks, "action": args.action, "runner_arguments": argv,
              "config_sha256": hashlib.sha256((HERE / "config.yaml").read_bytes()).hexdigest(),
              "agent_source_sha256": {
                  p.relative_to(PROJECT_ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in sorted(sources)},
              "token_budget_semantics": "SDK input + cache reads/writes + output across root, summaries and delegated requests"}
    if args.action == "run":
        load_environment()
        cfg = Config(model_override=args.model)
        result.update(model=cfg.model, provider=cfg.provider, endpoint_host=urlsplit(cfg.base_url).hostname)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "check", "run", "oracle"))
    parser.add_argument("--split", choices=("dev", "final", "all"), default="dev")
    parser.add_argument("--task", action="append", default=[])
    parser.add_argument("--profile", choices=("bash", "files", "full", "subagent"), default="full")
    parser.add_argument("--model")
    parser.add_argument("--attempts", type=int, default=1)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--max-tokens", type=int, default=100000)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if min(args.attempts, args.concurrency, args.max_tokens) <= 0:
        parser.error("attempts, concurrency and max-tokens must be positive")
    try:
        data = registry()
        tasks = select(data, args.split, args.task)
        if args.action == "list":
            for task in tasks:
                print(f"{task['id']:30} {task['category']:15} {task['split']}")
            return 0
        lock = build()
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Suite validation failed: {exc}\n")
    print(f"Suite {lock['version']} | selected={len(tasks)} | SHA256 {lock['manifest_sha256']}")
    if args.action == "check":
        return 0
    from evals.terminal_bench import runner
    child_args = command(args, tasks)
    if not args.dry_run:
        plan = provenance(args, lock, tasks, child_args)
        runner.RESULTS.mkdir(parents=True, exist_ok=True)
        path = runner.RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}-suite-plan.json"
        path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
        print(f"Experiment plan: {path}")
    return runner.main(child_args)


if __name__ == "__main__":
    raise SystemExit(main())
