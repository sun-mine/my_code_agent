"""Local Harbor runner. Run from the repository root."""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import yaml

from components.config import Config, PROJECT_ROOT, load_environment
from .analyze import report

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
PROFILES = ("bash", "files", "full", "subagent")


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def doctor(oracle=False, model=None):
    ok = True
    try:
        installed = version("harbor")
        print("Harbor", installed)
        ok = installed == "0.28.0" and bool(shutil.which("harbor"))
        if not oracle:
            from .adapter import MyCodeAgent, agent_env
            agent_env(model)
            print("Agent", MyCodeAgent.name(), "| provider", Config().provider)
    except (PackageNotFoundError, ImportError, ValueError) as exc:
        print("Harbor / model:", exc)
        ok = False
    for command in (["docker", "compose", "version"], ["docker", "version", "--format", "{{.Server.Version}}"]):
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=15)
            print(" ".join(command[:2]), (result.stdout.strip() or result.stderr.strip())[-400:])
            ok &= result.returncode == 0
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(exc)
            ok = False
    return ok


def command(args, config, name, profile):
    cmd = ["harbor", "run", "-e", "docker", "-o", str(RESULTS), "--job-name", name]
    local = getattr(args, "path", None)
    source = ["-p", str(local.resolve())] if local else None
    if args.action == "oracle":
        cmd += (source or ["-t", "hello-world/hello-world"]) + [
            "-a", "oracle", "-n", str(positive(args.concurrency or 1))]
        for task in args.task:
            cmd.extend(["-i", task])
        return cmd
    mode = config["modes"][args.mode]
    model = Config(model_override=args.model).model
    if not model:
        raise ValueError("Missing model. Set --model or configure the provider model.")
    cmd += (source or ["-d", config["dataset"]]) + ["-a", "evals.terminal_bench.adapter:MyCodeAgent",
            "-m", model, "--skip-model-parsing-and-provider-mapping",
            "-n", str(positive(args.concurrency or mode["concurrency"])),
            "-k", str(positive(args.attempts or mode["attempts"])), "--ak", f"profile={profile}"]
    for key in ("max_steps", "max_tool_calls", "timeout"):
        cmd.extend(["--ak", f"{key}={positive(config['agent'][key])}"])
    if getattr(args, "diagnostic_checks", False):
        cmd.extend(["--ak", "diagnostic_checks=true"])
    limit = args.limit or mode["limit"]
    single_local = local is not None and (local / "task.toml").is_file()
    if limit is not None and not single_local:
        cmd.extend(["-l", str(positive(limit))])
    for task in args.task:
        # Harbor Hub matches namespaced task IDs. Keep qualified filters intact.
        if not local and "/" not in task and "/" in config["dataset"].partition("@")[0]:
            task = f"*/{task}"
        cmd.extend(["-i", task])
    return cmd


def job_passed(job, summary):
    """A partial set of passing trial files is not a completed experiment."""
    try:
        result = json.loads((job / "result.json").read_text())
    except (OSError, ValueError):
        print("Missing or invalid Harbor job result", file=sys.stderr)
        return False
    expected = result.get("n_total_trials")
    stats = result.get("stats") or {}
    complete = (bool(result.get("finished_at"))
                and isinstance(expected, int) and expected > 0
                and summary["trials"] == expected
                and stats.get("n_completed_trials") == expected
                and all(stats.get(key, 0) == 0 for key in (
                    "n_errored_trials", "n_running_trials", "n_pending_trials", "n_cancelled_trials")))
    if not complete:
        print(f"Incomplete experiment: planned={expected}, recorded={summary['trials']}", file=sys.stderr)
    return complete and summary["passed"] == expected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor")
    sub.add_parser("report").add_argument("job", type=Path, nargs="?")
    for action in ("oracle", "run"):
        run = sub.add_parser(action)
        run.add_argument("--dry-run", action="store_true")
        run.add_argument("--path", type=Path, help="local Harbor task or task collection directory")
        run.add_argument("--task", action="append", default=[])
        run.add_argument("--concurrency", type=positive)
    run.add_argument("--config", type=Path, default=HERE / "config.yaml")
    run.add_argument("--mode", choices=("smoke", "small", "full", "ablation"), default="smoke")
    run.add_argument("--profile", choices=PROFILES)
    run.add_argument("--model")
    run.add_argument("--diagnostic-checks", action="store_true")
    run.add_argument("--max-tokens", type=positive)
    for flag in ("attempts", "limit"):
        run.add_argument("--" + flag, type=positive)
    args = parser.parse_args(argv)
    if args.action == "report":
        job = args.job or max((p for p in RESULTS.glob("*") if p.is_dir()),
                              default=None, key=lambda p: p.name)
        if not job:
            parser.error("No job found")
        report(job)
        return 0
    if args.action != "oracle":
        load_environment()
    if args.action == "doctor":
        return 0 if doctor() else 1
    oracle = args.action == "oracle"
    if args.path is not None and not args.path.is_dir():
        parser.error("--path must be an existing local task or task collection directory")
    single_local = args.path is not None and (args.path / "task.toml").is_file()
    if single_local:
        from harbor.models.task.task import Task
        if not Task.is_valid_dir(args.path):
            parser.error("incomplete local task; check task.toml, instruction, environment and verifier files")
    if single_local and (args.task or (not oracle and args.limit not in (None, 1))):
        parser.error("one local task is already selected; --task and --limit > 1 only apply to collections")
    if oracle and args.task and args.path is None:
        parser.error("oracle --task requires a local task collection --path")
    if not oracle and args.path and args.diagnostic_checks:
        parser.error("--diagnostic-checks is only supported for the published vf2 task")
    if not oracle and args.diagnostic_checks and args.task not in (
        ["vf2-speedup-networkx"], ["terminal-bench/vf2-speedup-networkx"],
    ):
        parser.error("--diagnostic-checks requires exactly the vf2-speedup-networkx task")
    config = {} if oracle else yaml.safe_load(args.config.read_text())
    profiles = ["oracle"] if oracle else [args.profile or "full"]
    if not oracle and args.mode == "ablation":
        if args.profile or (not args.task and not single_local):
            parser.error("ablation requires fixed --task names or one local task directory")
        profiles = PROFILES
    if not oracle and args.max_tokens is not None:
        os.environ["AGENT_MAX_TOKENS"] = str(args.max_tokens)
    if not args.dry_run and not doctor(oracle, getattr(args, "model", None)):
        return 1
    environment = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    failed = False
    for profile in profiles:
        name = f"{stamp}-{'custom-' if args.path else ''}{profile}"
        cmd = command(args, config, name, profile)
        print(shlex.join(cmd), flush=True)
        if args.dry_run:
            continue
        status = subprocess.run(cmd, cwd=PROJECT_ROOT, env=environment).returncode
        job = RESULTS / name
        if any(job.glob("*/result.json")):
            summary = report(job)
            failed |= not job_passed(job, summary)
        elif not status:
            print("No trial result produced", file=sys.stderr)
            return 1
        if status:
            return status
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
