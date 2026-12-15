"""Local Harbor runner. Run from the repository root."""
import argparse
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
    if args.action == "oracle":
        return cmd + ["-t", "hello-world/hello-world", "-a", "oracle", "-n", "1"]
    mode = config["modes"][args.mode]
    model = Config(model_override=args.model).model
    if not model:
        raise ValueError("Missing model. Set --model or configure the provider model.")
    cmd += ["-d", config["dataset"], "-a", "evals.terminal_bench.adapter:MyCodeAgent",
            "-m", model, "--skip-model-parsing-and-provider-mapping",
            "-n", str(positive(args.concurrency or mode["concurrency"])),
            "-k", str(positive(args.attempts or mode["attempts"])), "--ak", f"profile={profile}"]
    for key in ("max_steps", "max_tool_calls", "timeout"):
        cmd.extend(["--ak", f"{key}={positive(config['agent'][key])}"])
    if getattr(args, "diagnostic_checks", False):
        cmd.extend(["--ak", "diagnostic_checks=true"])
    limit = args.limit or mode["limit"]
    if limit is not None:
        cmd.extend(["-l", str(positive(limit))])
    for task in args.task:
        # Harbor Hub matches namespaced task IDs. Keep qualified filters intact.
        if "/" not in task and "/" in config["dataset"].partition("@")[0]:
            task = f"*/{task}"
        cmd.extend(["-i", task])
    return cmd


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor")
    sub.add_parser("report").add_argument("job", type=Path, nargs="?")
    for action in ("oracle", "run"):
        run = sub.add_parser(action)
        run.add_argument("--dry-run", action="store_true")
    run.add_argument("--config", type=Path, default=HERE / "config.yaml")
    run.add_argument("--mode", choices=("smoke", "small", "full", "ablation"), default="smoke")
    run.add_argument("--task", action="append", default=[])
    run.add_argument("--profile", choices=PROFILES)
    run.add_argument("--model")
    run.add_argument("--diagnostic-checks", action="store_true")
    run.add_argument("--max-tokens", type=positive)
    for flag in ("attempts", "limit", "concurrency"):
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
    if not oracle and args.diagnostic_checks and args.task not in (
        ["vf2-speedup-networkx"], ["terminal-bench/vf2-speedup-networkx"],
    ):
        parser.error("--diagnostic-checks requires exactly the vf2-speedup-networkx task")
    config = {} if oracle else yaml.safe_load(args.config.read_text())
    profiles = ["oracle"] if oracle else [args.profile or "full"]
    if not oracle and args.mode == "ablation":
        if args.profile or not args.task:
            parser.error("ablation compares all profiles on fixed --task names")
        profiles = PROFILES
    if not oracle and args.max_tokens is not None:
        os.environ["AGENT_MAX_TOKENS"] = str(args.max_tokens)
    if not args.dry_run and not doctor(oracle, getattr(args, "model", None)):
        return 1
    environment = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    for profile in profiles:
        name = f"{stamp}-{profile}"
        cmd = command(args, config, name, profile)
        print(shlex.join(cmd), flush=True)
        if args.dry_run:
            continue
        status = subprocess.run(cmd, cwd=PROJECT_ROOT, env=environment).returncode
        job = RESULTS / name
        if any(job.glob("*/result.json")):
            summary = report(job)
            if oracle and summary["passed"] != 1:
                return 1
        elif not status:
            print("No trial result produced", file=sys.stderr)
            return 1
        if status:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
