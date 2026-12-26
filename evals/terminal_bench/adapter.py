"""Harbor 0.28 installed agent. The task image and verifier remain untouched."""
import json
import os
import shlex
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.installed.base import BaseInstalledAgent
from components.config import Config, PROJECT_ROOT

HOME = "/installed-agent/my-code-agent"


def stage(dest, root=PROJECT_ROOT):
    files = [Path(p) for p in ("agent_cli.py", "evals/__init__.py",
             "evals/terminal_bench/__init__.py", "evals/terminal_bench/metrics.py")]
    for folder in ("core", "components", "tools"):
        files.extend(p.relative_to(root) for p in (root / folder).rglob("*.py"))
    for relative in files:
        source = root / relative
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"Invalid agent source: {relative}")
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def agent_env(model):
    cfg = Config(model_override=model)
    cfg.client_kwargs()
    prefix = cfg.provider.upper()
    url = os.getenv("TB_CONTAINER_BASE_URL") or cfg.base_url
    if url.startswith(("http://localhost:", "http://127.0.0.1:")):
        raise ValueError("Set TB_CONTAINER_BASE_URL to an endpoint reachable inside Docker")
    return {"LLM_PROVIDER": cfg.provider, f"{prefix}_MODEL": cfg.model,
            f"{prefix}_BASE_URL": url, f"{prefix}_API_KEY": cfg.api_key,
            f"{prefix}_AUTH_MODE": cfg.auth_mode,
            "AGENT_MAX_TOKENS": str(cfg.run_limits.max_tokens),
            "AGENT_CONTEXT_WINDOW": str(cfg.context_window),
            "AGENT_READ_WORKERS": str(cfg.read_workers),
            "AGENT_ADAPTIVE_PLANNING": str(int(cfg.adaptive_planning)),
            "AGENT_PLAN_WORKERS": str(cfg.plan_workers),
            "AGENT_MAX_REPLANS": str(cfg.plan_revisions),
            "AGENT_PARALLEL_WRITES": str(int(cfg.parallel_writes)),
            "AGENT_XML_TOOLS": str(int(cfg.xml_tools)),
            "AGENT_AUTO_COMPACTION": str(int(cfg.auto_compaction)),
            "TOKEN_THRESHOLD": str(cfg.token_threshold)}


class MyCodeAgent(BaseInstalledAgent):
    @staticmethod
    def name():
        return "my-code-agent"

    def __init__(self, *args, profile="full", max_steps=100, max_tool_calls=200,
                 timeout=900, diagnostic_checks=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.diagnostic_checks = str(diagnostic_checks).lower() == "true"
        self.args = ["--profile", profile, "--max-steps", str(max_steps),
                     "--max-tool-calls", str(max_tool_calls), "--timeout", str(timeout)]

    async def install(self, environment):
        await self.exec_as_root(environment, command=f"mkdir -p {HOME}")
        with TemporaryDirectory() as tmp:
            stage(Path(tmp))
            await environment.upload_dir(Path(tmp), HOME)
        # Keep the task's site-packages and PATH intact. uv can supply Python
        # for images with missing venv support or an old system interpreter.
        check = await environment.exec(command=(
            f"python3 -I -c 'import sys; assert sys.version_info >= (3, 10)' && "
            f"python3 -I -m venv {HOME}/venv"), user="root")
        deps = "anthropic==1.11.0 python-dotenv==1.2.3 jsonschema==4.26.0"
        if check.return_code == 0:
            install = f"{HOME}/venv/bin/python -I -m pip install --disable-pip-version-check {deps}"
        else:
            await self.ensure_system_dependencies(environment, ("curl",))
            install = (
                f"export UV_INSTALL_DIR={HOME}/bin UV_PYTHON_INSTALL_DIR={HOME}/python UV_NO_MODIFY_PATH=1; "
                f"curl -fsSL https://astral.sh/uv/install.sh -o {HOME}/uv.sh && sh {HOME}/uv.sh && "
                f"{HOME}/bin/uv venv --clear --python 3.12 {HOME}/venv && "
                f"{HOME}/bin/uv pip install --python {HOME}/venv/bin/python {deps}")
        await self.exec_as_root(environment, command=(
            f"cd {HOME} && ( {install} ) && chmod -R a+rX {HOME} && "
            f"venv/bin/python -E -s agent_cli.py --help"))

    async def run(self, instruction, environment, context):
        prompt = f"{HOME}/instruction.txt"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "instruction.txt"
            rendered = self.render_instruction(instruction)
            if self.diagnostic_checks:
                rendered += (
                    "\n\nDiagnostic verification order for this run: verify the package import "
                    "from /app as soon as the package entry point exists. Add a small executable "
                    "check for Graph and DiGraph construction, edge access, and attributes. "
                    "Check all three isomorphism interfaces on small graphs before optimizing speed. "
                    "Rerun the relevant checks after each change."
                )
            path.write_text(rendered)
            path.chmod(0o644)
            await environment.upload_file(path, prompt)
        command = shlex.join([f"{HOME}/venv/bin/python", "-E", "-s", f"{HOME}/agent_cli.py",
                              "--installed", "--prompt-file", prompt, "--output",
                              str(self.environment_logs_dir / "metrics.json"), *self.args])
        await self.exec_as_agent(environment, command=command, env=agent_env(self.model_name))

    def populate_context_post_run(self, context):
        path = self.logs_dir / "metrics.json"
        if path.is_file() and not path.is_symlink():
            data = json.loads(path.read_text())
            context.metadata = data
            if data.get("llm_calls") and not data.get("usage_incomplete"):
                context.n_input_tokens = data["input_tokens"]
                context.n_cache_tokens = data["cache_tokens"]
                context.n_output_tokens = data["output_tokens"]
