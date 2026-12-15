"""Execute one task. The process exit status is never a verifier score."""
import argparse
import contextlib
import os
import sys
from dataclasses import replace
from pathlib import Path

from anthropic import Anthropic
from components.config import Config, load_environment
from core.bootstrap import PROFILES, create_agent
from evals.terminal_bench.metrics import MeteredClient, Record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    prompts = parser.add_mutually_exclusive_group(required=True)
    prompts.add_argument("--prompt")
    prompts.add_argument("--prompt-file", type=Path)
    parser.add_argument("--workdir", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, default=Path(".agent/result.json"))
    parser.add_argument("--model")
    parser.add_argument("--profile", choices=PROFILES, default="full")
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--max-tool-calls", type=int)
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--installed", action="store_true", help="Ignore local .env and verification overrides")
    args = parser.parse_args(argv)
    prompt = args.prompt_file.read_text() if args.prompt_file else args.prompt
    if not prompt.strip() or not args.workdir.is_dir():
        parser.error("Expected a nonempty prompt and an existing workdir")
    if not args.installed:
        load_environment()
    cfg = Config(workdir=args.workdir, model_override=args.model)
    if args.installed:
        cfg.verification_command = None
    overrides = dict(max_rounds=args.max_steps, max_seconds=args.timeout,
                     max_tool_calls=args.max_tool_calls)
    cfg.run_limits = replace(cfg.run_limits, **{k: v for k, v in overrides.items() if v is not None})
    record = Record(args.output.resolve(), cfg.api_key)
    record.data.update(model=cfg.model, profile=args.profile)
    record.save()
    for key in list(os.environ):
        if key.endswith(("_API_KEY", "_AUTH_TOKEN")) or key in {"GITHUB_MCP_TOKEN", "A2A_REVIEW_TOKEN"}:
            os.environ.pop(key)
    os.chdir(cfg.workdir)
    with Anthropic(**cfg.client_kwargs(), max_retries=0, timeout=cfg.run_limits.max_seconds) as sdk:
        client = MeteredClient(sdk, record)
        client._transcript_dir = record.output.parent / "transcripts"
        with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            runtime = create_agent(cfg, client, profile=args.profile, event_callback=record)
            answer = runtime.agent.run([{"role": "user", "content": prompt}])
    if not args.installed:
        print(answer or "")
    print(f"{record.data['outcome']} | {record.output}", file=sys.stderr)
    return 0 if record.data["outcome"] in {"completed", "incomplete"} else 1


if __name__ == "__main__":
    sys.exit(main())
