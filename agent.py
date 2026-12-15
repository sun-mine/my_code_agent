
import json
import time
from anthropic import Anthropic
from components.config import Config, load_environment

load_environment()

from components.compactor import auto_compact
from core.bootstrap import create_agent


def main():
    cfg = Config()
    client = Anthropic(**cfg.client_kwargs())
    model = cfg.model
    runtime = create_agent(cfg, client)
    agent, bus, task_mgr = runtime.agent, runtime.bus, runtime.task_mgr
    team, memory = runtime.team, runtime.memory
    safety, error_recovery = runtime.safety, runtime.error_recovery

    print(f"Agent started at {cfg.workdir}")
    print("记忆系统、安全机制已启用")
    print("输入 /help 查看命令")
    history = []
    while True:
        try:
            query = input("\033[36ms_full >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            # 保存会话快照
            session_id = f"session_{int(time.time())}"
            memory.save_session_snapshot(session_id)
            print(f"会话已保存: {session_id}")
            break
        if query.strip() == "/compact":
            if history:
                history[:] = auto_compact(client, model, history)
            continue
        if query.strip() == "/tasks":
            print(task_mgr.list_all())
            continue
        if query.strip() == "/team":
            print(team.list_all())
            continue
        if query.strip() == "/inbox":
            print(json.dumps(bus.read_inbox("lead"), indent=2))
            continue
        if query.strip() == "/memory":
            stats = memory.get_memory_stats()
            print(json.dumps(stats, indent=2, ensure_ascii=False))
            continue
        if query.strip() == "/safety":
            stats = safety.get_safety_stats()
            print(json.dumps(stats, indent=2, ensure_ascii=False))
            continue
        if query.strip() == "/checkpoints":
            checkpoints = safety.list_checkpoints(10)
            for cp in checkpoints:
                print(f"[{cp['id']}] {cp['name']} - {cp['datetime']}")
            continue
        if query.strip() == "/errors":
            print(error_recovery.analyze_error_pattern())
            continue
        if query.strip() == "/help":
            print("""
可用命令:
  /compact      - 压缩对话历史
  /tasks        - 查看任务列表
  /team         - 查看团队成员
  /inbox        - 查看收件箱
  /memory       - 查看记忆统计
  /safety       - 查看安全统计
  /checkpoints  - 查看检查点列表
  /errors       - 查看错误分析
  /help         - 显示帮助
  q/exit        - 退出
            """)
            continue
        history.append({"role": "user", "content": query})
        
        try:
            agent.run(history)
        except Exception as e:
            # 使用错误恢复系统处理未捕获的错误
            error_info = error_recovery.handle_error(e, {"operation": "agent_run"})
            print(f"\n错误: {error_info['message']}")
            print("\n恢复建议:")
            for i, suggestion in enumerate(error_info['suggestions'], 1):
                print(f"  {i}. {suggestion}")
        
        # 打印最后一条回复文本
        last_msg = history[-1]
        if isinstance(last_msg.get("content"), list):
            for block in last_msg["content"]:
                if hasattr(block, "text"):
                    print(block.text)
        print()

if __name__ == "__main__":
    main()
