import json
import threading
import time
from anthropic import Anthropic
from components.message_bus import MessageBus
from components.task_manager import TaskManager
from components.config import Config
from core.tool_runtime import ToolStep
from components.compactor import microcompact

class TeammateManager:
    def __init__(self, bus: MessageBus, task_mgr: TaskManager, client: Anthropic, model: str, config: Config):
        self.bus = bus
        self.task_mgr = task_mgr
        self.client = client
        self.model = model
        self.config = config
        self.team_dir = config.team_dir
        self.team_dir.mkdir(exist_ok=True)
        self.config_path = self.team_dir / "config.json"
        self.team_config = self._load_config()
        self.threads = {}
        self.poll_interval = 5
        self.idle_timeout = 60

    def _load_config(self) -> dict:
        if self.config_path.exists():
            return json.loads(self.config_path.read_text())
        return {"team_name": "default", "members": []}

    def _save_config(self):
        self.config_path.write_text(json.dumps(self.team_config, indent=2))

    def _find_member(self, name: str) -> dict:
        for m in self.team_config["members"]:
            if m["name"] == name:
                return m
        return None

    def spawn(self, name: str, role: str, prompt: str, executor=None, parent_call=None, parent_step=None) -> str:
        if not executor or not parent_step:
            return "Error: missing delegation scope"
        member = self._find_member(name)
        if member and member["status"] not in ("idle", "shutdown"):
            return f"Error: '{name}' is currently {member['status']}"
        if member:
            member["status"] = "working"
            member["role"] = role
        else:
            member = {"name": name, "role": role, "status": "working"}
            self.team_config["members"].append(member)
        self._save_config()
        t = threading.Thread(target=self._loop, args=(name, role, prompt, executor, parent_call, parent_step), daemon=True)
        self.threads[name] = t
        t.start()
        return f"Spawned '{name}' (role: {role})"

    def _loop(self, name, role, prompt, executor, parent_call, parent_step):
        team_name = self.team_config["team_name"]
        sys = f"You are '{name}', role: {role}, team: {team_name}. Use tools to complete tasks. Use idle when done."
        msgs = [{"role": "user", "content": prompt}]
        allowed = {"bash", "read_file", "write_file", "edit_file", "send_message",
                   "idle", "claim_task", "read_artifact"}
        tools = [t for t in parent_step.tools if t["name"] in allowed]
        handlers = dict(parent_step.bindings)
        handlers.update(idle=lambda **_: "Entering idle.",
                        send_message=lambda **kw: self.bus.send(name, kw["to"], kw["content"]),
                        claim_task=lambda **kw: self.task_mgr.claim(kw["task_id"], name))
        while not executor.cancelled() and not executor.exhausted:
            for _ in range(50):
                if executor.cancelled() or executor.exhausted:
                    self._set_status(name, "shutdown")
                    return
                inbox = self.bus.read_inbox(name)
                for msg in inbox:
                    if msg.get("type") == "shutdown_request":
                        self._set_status(name, "shutdown")
                        return
                    msgs.append({"role": "user", "content": json.dumps(msg)})
                try:
                    active = [t for t in tools if parent_step.active(t["name"])]
                    step = ToolStep(active, handlers, current=lambda: (
                        [t for t in active if parent_step.active(t["name"])], handlers))
                    request = dict(model=self.model, system=sys, messages=microcompact(msgs), tools=step.tools)
                    budget = executor.request_budget(request)
                    if budget <= 0:
                        self._set_status(name, "shutdown")
                        return
                    resp = self.client.messages.create(**request, max_tokens=budget)
                    if executor.cancelled():
                        self._set_status(name, "shutdown")
                        return
                    executor.on_usage(getattr(resp, "usage", None), "team")
                except Exception:
                    self._set_status(name, "idle")
                    return
                msgs.append({"role": "assistant", "content": resp.content})
                if resp.stop_reason != "tool_use":
                    break
                results = []
                idle_now = False
                for blk in resp.content:
                    if blk.type == "tool_use":
                        out = executor.execute(step, blk, "team", name, parent_call)
                        if blk.name == "idle" and not out.is_error:
                            idle_now = True
                        results.append({"type": "tool_result", "tool_use_id": blk.id,
                                        "content": out.model_content(), "is_error": out.is_error})
                msgs.append({"role": "user", "content": results})
                if idle_now:
                    break
            # 空闲轮询
            self._set_status(name, "idle")
            resume = False
            for _ in range(self.idle_timeout // max(1, self.poll_interval)):
                time.sleep(self.poll_interval)
                if executor.cancelled():
                    self._set_status(name, "shutdown")
                    return
                inbox = self.bus.read_inbox(name)
                if inbox:
                    for msg in inbox:
                        if msg.get("type") == "shutdown_request":
                            self._set_status(name, "shutdown")
                            return
                        msgs.append({"role": "user", "content": json.dumps(msg)})
                    resume = True
                    break
            if not resume:
                self._set_status(name, "shutdown")
                return
            self._set_status(name, "working")
        self._set_status(name, "shutdown")

    def _set_status(self, name: str, status: str):
        m = self._find_member(name)
        if m:
            m["status"] = status
            self._save_config()

    def list_all(self) -> str:
        if not self.team_config["members"]:
            return "No teammates."
        lines = [f"Team: {self.team_config['team_name']}"]
        for m in self.team_config["members"]:
            lines.append(f"  {m['name']} ({m['role']}): {m['status']}")
        return "\n".join(lines)

    def member_names(self) -> list:
        return [m["name"] for m in self.team_config["members"]]
