"""Shared construction for interactive and one-shot agent processes."""
from types import SimpleNamespace
from core.loop import AgentLoop
from tools.base import set_workdir
from components.todo_manager import TodoManager
from components.skill_loader import SkillLoader
from components.task_manager import TaskManager
from components.message_bus import MessageBus
from components.team_manager import TeammateManager
from components.background_manager import BackgroundManager
from components.memory_manager import MemoryManager
from components.evolution import Evolution
from components.safety_manager import SafetyManager
from components.error_recovery import ErrorRecoveryManager, init_error_recovery
from tools import get_all_tools, create_all_handlers
from core.subagent import delegate, TASK_TOOL
from core.context_runtime import MemoryProvider
from components.runtime_store import ARTIFACT_TOOL


PROFILES = ("bash", "files", "full", "subagent")


def create_agent(cfg, client, *, profile=None, event_callback=None):
    if profile is not None and profile not in PROFILES:
        raise ValueError(f"Unknown profile: {profile}")
    set_workdir(cfg.workdir)
    model = cfg.model

    # 初始化基础组件
    skills = SkillLoader(cfg.skills_dir)
    bus = MessageBus(cfg.team_dir / "inbox")
    task_mgr = TaskManager(cfg.tasks_dir)
    bg = BackgroundManager(cfg.workdir)
    team = TeammateManager(bus, task_mgr, client, model, cfg)
    todo = TodoManager()

    # 初始化新组件：记忆、安全、错误恢复
    memory = MemoryManager(cfg.workdir)
    if profile is None and getattr(cfg, "evolution", False):
        skills.evolution = Evolution(memory, planning=cfg.adaptive_planning)
    safety = SafetyManager(cfg.workdir)
    error_recovery = ErrorRecoveryManager(cfg.workdir, memory, safety)
    init_error_recovery(error_recovery)

    if profile is None:
        print("创建初始检查点...")
        checkpoint = safety.create_checkpoint("session_start", "会话启动时的初始快照")
        print(f"初始检查点: {checkpoint}")

    # 将组件传入工具注册表（自动发现）
    tools = get_all_tools()
    handlers = create_all_handlers(
        todo_manager=todo,
        skill_loader=skills,
        task_manager=task_mgr,
        message_bus=bus,
        team_manager=team,
        background=bg,
        config=cfg,
        memory=memory,
        safety=safety,
        compactor=None,
    )
    handlers["task"] = delegate(client, model)
    tools = [tool for tool in tools if tool["name"] in handlers]
    tools.extend([TASK_TOOL, ARTIFACT_TOOL])

    # 自动生成工具列表描述
    tool_names = [t["name"] for t in tools]
    system = f"""You are a coding agent at {cfg.workdir}. Use tools to solve tasks.
Available tools: {', '.join(tool_names)}.
Prefer task_create/task_update/task_list for multi-step work.
Use TodoWrite for short checklists.
Use task for subagent delegation.
Use load_skill for specialized knowledge.

Skills available:
{skills.descriptions()}"""

    if profile is not None:
        from tools import get_all_categories
        categories = get_all_categories()
        names = {"bash"}
        if profile != "bash":
            names.update({"read_file", "write_file", "edit_file", "list_files", "glob", "grep"})
        if profile in {"full", "subagent"}:
            names.update({"lookup_symbol", "compress", "background_run", "check_background", "TodoWrite"})
            for category in ("memory", "task", "safety"):
                names.update(categories[category])
        if profile == "subagent":
            names.add("task")
        if profile in {"full", "subagent"}:
            names.add("read_artifact")
        handlers = {k: v for k, v in handlers.items() if k in names}
        tools = [t for t in tools if t["name"] in names]
        system = (f"You are a coding agent at {cfg.workdir}. Solve the task autonomously. "
                  "Use the available tools to apply changes and check your work. "
                  "Do not ask the user for input. Respect the task boundaries.")

    agent = AgentLoop(
        event_callback=event_callback,
        workspace=cfg.workdir,
        context_window=cfg.context_window,
        read_workers=cfg.read_workers,
        xml_tools=cfg.xml_tools,
        auto_compaction=cfg.auto_compaction,
        adaptive_planning=cfg.adaptive_planning and profile in (None, "full", "subagent"),
        plan_workers=cfg.plan_workers, max_replans=cfg.plan_revisions,
        parallel_writes=cfg.parallel_writes,
        evolution=skills.evolution,
        context_providers=(MemoryProvider(memory),) if profile in (None, "full", "subagent") else (),
        client=client,
        model=model,
        system=system,
        tools=tools,
        tool_handlers=handlers,
        bg=bg,
        bus=bus,
        todo_manager=todo,
        token_threshold=cfg.token_threshold,
        limits=cfg.run_limits,
        verification_command=cfg.verification_command,
    )

    return SimpleNamespace(agent=agent, bus=bus, task_mgr=task_mgr, team=team,
                           memory=memory, safety=safety, error_recovery=error_recovery)
