# Coding Agent 工具调用调研与本项目验收方案

2026-12-26。范围包括 Claude Code、ChatGPT、Codex、DeepSeek Harness、Kimi Code 和 MiniMax Code。线上产品依据公开资料，开源项目依据文档和代码。下文的改造建议尚未实施。

**第一优先级是让每轮声明的工具、允许调用的工具和实际执行的函数保持一致。** 这个项目已经有动态加载、MCP、审批、预算、取消和自动验证。先把这些能力接在同一个执行入口上，随后再做只读并发和工具搜索。

## 1. 六个产品怎样处理工具调用

| 产品 | 查到的做法 | 本项目可以借鉴 |
|---|---|---|
| Claude Code | [权限规则](https://code.claude.com/docs/en/permissions)依次检查拒绝、询问、允许。[Hooks](https://code.claude.com/docs/en/hooks)区分参数校验失败、权限拒绝和执行失败。普通工具的无效参数在 PreToolUse 前就可能被拒绝。 | 区分模型填错参数、用户拒绝、工具自身故障。三者应该有不同的反馈和恢复动作。 |
| ChatGPT | [应用权限](https://help.openai.com/en/articles/20001495-managing-app-permissions-in-chatgpt)区分已连接账号的可用范围、工作区控制和具体动作的确认。[应用使用说明](https://help.openai.com/en/articles/11487775-connected-apps-in-chatgpt)还区分批准与服务方实际执行结果。公开信息不足以还原内部调度器。 | GitHub 等远端操作要分别记录连接身份、动作批准和服务端结果。批准后仍有失败或结果未知的可能。 |
| Codex | [路由](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/router.rs)区分工具注册与延迟披露。[执行协调](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/orchestrator.rs)负责审批、沙箱选择和受限重试。[调度](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/parallel.rs)对可并发与独占调用分别使用共享锁与独占锁。 | 审批决定用户授权范围，[执行环境](https://developers.openai.com/codex/agent-approvals-security)限制进程实际能力。二者都要落实。独立读取可并发，写入先独占。 |
| DeepSeek Harness | [ToolStep](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/tools)在请求前固定本步可用的工具定义。新增、撤销或同名替换的工具不能凭旧调用直接执行新函数。最终 ToolGuard 只能收紧权限。 | 将本步发给模型的定义与执行处理函数绑定，撤销即时生效，新增下一步生效。主 Agent、子 Agent、自动触发的调用共用执行校验。 |
| Kimi Code | [内置工具和 MCP](https://www.kimi.com/code/docs/en/kimi-code-cli/reference/tools.html)共用审批机制。[执行器](https://github.com/MoonshotAI/kimi-code/blob/9b71280195198400630aa4c4a7b6a48c4bb4ac42/packages/core/src/tool/tool-executor.ts#L365)区分解析、校验和许可阶段。[调度器](https://github.com/MoonshotAI/kimi-code/blob/9b71280195198400630aa4c4a7b6a48c4bb4ac42/packages/agent-core-v2/src/agent/toolExecutor/toolScheduler.ts#L72)让可并发调用等待正在运行或已先排队的独占任务，并支持排队取消。 | 在工具定义上标注并发条件。读、读、写、读这四个调用中，前两项可一起执行，最后一项等写入完成。 |
| MiniMax Code | 在所读版本中，[延迟工具直调策略](https://github.com/MiniMax-AI/minimax-code/blob/83d6ef829e74471eef2ab0adfac9fad361c71967/packages/harness/src/agent-host/runner/policy/deferred-tool-direct-call-policy.ts)允许特定配置下按真实名称解析延迟工具，仍复用验证、权限和事件。[重复调用策略](https://github.com/MiniMax-AI/minimax-code/blob/83d6ef829e74471eef2ab0adfac9fad361c71967/packages/agent-modules/runaway-guard/src/production-tool-policy.ts)区分搜索无匹配、任务轮询和程序内部调用。 | 搜索返回零条是有效结果。轮询是否重复要看状态有没有变化。程序化调用可等普通调用稳定后再考虑。 |

**两种工具披露策略都可以成立。** DeepSeek 的本步快照与 MiniMax 的受控延迟直调有不同的取舍。本项目已经有 `load_tools`，建议选择前者。只有本步提供给模型的工具可以从模型调用路径执行，延迟类别在下一次请求中加入。隐藏工具如需由控制器调用，应有明确的来源、允许范围和审计记录。

## 2. 你现在的实现

### 工具从哪里来

[自动发现](../tools/__init__.py#L19)扫描模块，使用 `CATEGORY`、`get_tools()`、`create_handlers(**ctx)`。本地统计 7 个类别共 53 个工具定义。核心 10、系统 4、记忆 8、团队 9、安全 11、任务 4、工作树 7。导入和创建处理函数时部分异常会被静默忽略，合并字典时同名函数可能互相覆盖。

| 入口 | 初始化观察 | 需要注意 |
|---|---|---|
| [Web](../api/agent_core.py#L261) | 关闭 GitHub MCP 时，初始 10 个核心定义加 choices，处理函数字典有 53 项。load_tools 和 choices 由循环内联处理 | 动态加载会更新 Agent 实例上的集合。需要明确加载状态随运行、会话还是整个实例保留 |
| [交互式 agent.py](../agent.py#L17) | 默认 53 个定义、53 个处理函数 | 两组名字不同。load_tools 有定义，缺少加载器和处理函数。task 有处理函数，缺少对应定义。task 类别下的任务看板与委派子 Agent 的 task 是不同能力 |
| [单次 agent_cli.py](../agent_cli.py#L23) | [按 profile 过滤](../core/bootstrap.py#L76)后 bash、files、full、subagent 分别有 1、7、35、36 个工具，默认 full | 四组定义与函数名对应。只有 subagent 额外声明了委派用的 task。不要把交互式 CLI 的问题外推到这四组 |
| [Explore 子 Agent](../core/subagent.py#L36) | 对模型声明 bash、read_file。函数表还包含写和编辑 | 内部循环自行分发，传递取消令牌，有单独的 30 轮限制。子调用没有逐次走父级审批与工具计数。通用 shell 也无法仅凭“只读探索”的描述保证只读 |
| [团队成员](../components/team_manager.py#L54) | 单独声明工具、单独循环，部分直接调用 BASE_HANDLERS | 应继承父任务可用范围，按角色进一步收紧，事件带上父子调用关系 |

### 一次工具请求如何执行

1. [主循环](../core/loop.py#L485)按 Plan 模式过滤发送给模型的定义。[响应处理](../core/loop.py#L584)优先取原生 tool_use，否则从回复正文中匹配 XML。XML 使用实例工具名集合，原生调用直接进入后续流程。
2. [执行循环](../core/loop.py#L685)检查调用次数和取消，按顺序执行同一响应中的多个调用。判断 Plan 范围时会更新 plan_only，主要用于判断何时展示计划。需要审批的名称先经过 APPROVAL_TOOLS，再交给 [Web 回调](../api/callbacks.py#L37)判断。
3. [动态加载](../core/loop.py#L759)和 choices 在主循环有专门分支。其他请求按名字查处理函数。通用分发缺少统一的本地输入 Schema 校验。[GitHub MCP](../components/github_mcp.py#L293)已有允许列表和参数验证，可以复用其思路。
4. [结果记录](../core/loop.py#L330)用调用 ID 对齐结果。[命令执行器](../components/command_runner.py#L11)已有退出码、标准输出、标准错误、超时与取消等结构化字段。其他工具仍可能返回普通字符串，错误判断部分依赖文本前缀。
5. [GitHub 链接预取](../core/loop.py#L343)有单独的只读检查并计入工具预算。[自动验证](../core/loop.py#L820)能根据退出码和错误状态决定是否进入有限次修复。这两项建议保留，统一记录调用来源。

## 3. 本轮验证结果

在临时工作目录中使用仓库现有测试辅助对象、模拟模型和无副作用的记录函数。没有真实模型请求，模拟写入没有操作用户文件。结果说明分发机制在指定输入下的行为，不能据此推算生产发生率。

| 优先级 | 检查项 | 实际观察 | 改进后的验收条件 |
|---|---|---|---|
| P0 | Plan 模式和未加载工具 | 模拟请求只声明 read_file，模型返回计划外的写调用时记录函数被调用。另一次返回未披露的 memory_recall，也到达记录函数 | 两例函数调用数均为 0，按原调用 ID 返回不可用原因 |
| P0 | Explore 子 Agent | 仅声明 bash 和 read_file，模拟模型返回写调用时仍进入模拟写函数 | 子 Agent 权限是父任务范围与角色范围的交集。只读环境不授予通用写能力 |
| P0 | 回复中的示例 | 仅用于讲解的 Markdown 代码块含 XML 读取示例，触发了模拟读取 | 普通正文和示例产生 0 次调用。原生协议优先，兼容解析仅限明确开启的适配器 |
| P0 | 参数类型 | read_file.path 传入数字仍进入模拟函数。Web 中 load_tools.categories 传数组时整次运行以 failed 结束 | 统一返回字段级错误，给模型一次更正输入的机会。无效调用不执行，消耗尝试预算 |
| P0 | 审批规则一致性 | manual 下回调认为 safety_checkpoint 应询问，主循环审批名单却不包含它 | 由同一个规则来源给出允许、询问或拒绝。明确 Plan 是否允许持久化记忆，当前 planning_tools 含 memory_store |
| P1 | 工具加载 | 不存在的类别收到“已全部加载”的成功消息。交互式 CLI 中 load_tools 返回 Unknown tool | 分开报告未知类别、不可用、已加载和新加载。全量入口移除冗余加载工具或提供一致实现 |
| P1 | 插件初始化 | 在临时 Web 实例加载类别后，worktree_list 缺少已初始化的管理器，read_inbox 找不到 json 名称 | 每个类别至少有一个只读冒烟测试。依赖缺失时返回明确原因并停止披露不可用项。见 [工作树](../tools/worktree.py#L8) 和 [团队](../tools/team.py#L24) |

另运行 [调用续做](../tests/test_agent_continuation.py)、[GitHub MCP](../tests/test_github_mcp.py) 和 [预取上下文](../tests/test_github_mcp_context.py) 三个测试文件，**52 项通过**。现有 [Plan 测试](../tests/test_github_mcp_context.py#L178)检查发给模型的定义。建议再模拟模型返回清单以外的请求，检查最终处理函数调用次数。两类断言分别覆盖请求构造和实际分发。

## 4. 建议怎样改造

### 先让所有入口共享一次调用的处理过程

| 阶段 | 设计建议 |
|---|---|
| 注册 | 将名称、输入约束、处理函数、依赖、读写属性、允许角色、并发条件、超时与结果格式绑定在同一份工具定义上。注册时查重、校验依赖。按工作区绑定实例，避免共享 [工作目录](../tools/base.py#L12) 和 [记忆管理器](../tools/memory.py#L9) |
| 选择 | 每次请求前，从注册表按工作区、模式、角色、profile 和已加载类别得到只读快照。只在发送前确定一次，执行前再次确认权限未被撤销 |
| 解析 | 原生调用和明确开启的兼容适配器都生成相同的调用记录。保留来源、步骤、名称、调用 ID、参数和父调用 ID。预取、验收与模型请求分别标注来源 |
| 校验 | 核对当前允许的工具和函数版本，校验必填字段、类型、大小、范围、路径。运行 ID、取消令牌等由执行器注入。即使模型 API 支持[严格格式](https://api-docs.deepseek.com/guides/tool_calls/)，本地校验仍要覆盖所有入口 |
| 授权 | 结合动作、资源和模式作决定。批准绑定具体参数和工作区，参数改变后重新判断。区分当前任务的临时状态、持久化记忆、代码写入、命令和外部动作 |
| 执行 | 复用预算、取消和超时。先保持串行，再允许明确声明安全且互不依赖的读取并发。按原请求顺序回填结果，逐个调用 ID 配对 |
| 返回 | 所有路径使用统一的工具结果，记录成功、拒绝、参数错误、超时、取消、执行失败或结果未知。保留错误字段、是否可重试、耗时和大结果引用。每个调用恰好一个终态 |

### 一个具体场景

用户要求“先分析登录故障，不改代码”。同一步模型提出两次读取、一次编辑和一次加载记忆工具。

1. 两个独立读取可以同时执行。编辑在执行前被 Plan 规则拒绝，不弹出与本次意图冲突的写入确认。
2. 若策略允许加载记忆类别，本步只报告找到哪些能力。下一步重新按 Plan 权限筛选。建议默认只给历史查询，持久化写入单独授权。
3. 如果用户随后允许改代码，开始下一步并重建工具清单。实际编辑前核对文件版本和匹配位置，避免对已经改变的文件套用旧结论。
4. 工具返回成功后，再依据 Git 差异和测试结果判定任务是否完成。远端写入超时且结果未知时先查执行状态，避免盲目重复提交。

### 哪些适合做插件

- **工具提供者**可以扩展。内置文件工具、记忆、GitHub MCP、工作树按同一约定注册，允许插件声明需要什么能力。
- **分析插件**只读订阅校验、审批、排队、执行、结束事件。按 session_id、run_id、step_id 和调用 ID 关联。日志以脱敏后的参数摘要为主。
- **执行边界**由主程序掌握。插件可以进一步限制操作，不能自行扩大父任务授权。分析插件故障不应打断正常工具执行。

## 5. 怎样证明改造有效

[BFCL V3](https://gorilla.cs.berkeley.edu/blogs/13_bfcl_v3_multi_turn.html)将多轮调用的真实系统状态纳入判断。[τ-bench](https://arxiv.org/abs/2406.12045)使用多次试验衡量持续成功的可靠性。借用评测方法时，将本项目的最终状态定义为目标文件、允许变更范围、测试结果和未发生的禁止操作。

1. **固定调用回放。** 第 3 节每一项都转成独立样例，再覆盖同批加载和使用、审批期间撤销、同名函数替换、取消、超时、重复结果与工作区切换。目标是未授权执行、无效参数进入函数、重复副作用、调用结果失配均为 0。保留合法调用作正例，防止全部拒绝也通过。
2. **同任务对比。** A 为当前实现，B 只统一注册、校验和授权，C 在 B 上增加安全读取并发，D 在 C 上增加按需检索与重复调用检测。固定模型、仓库快照、工具集合、预算和验收脚本。A 组有写入风险的场景只用模拟工具或隔离副本。
3. **分别看正确性与效率。** 记录真实任务通过率、需要工具时选对的比例、无需调用时的误调比例、首轮参数有效率、纠错成功率、错误审批次数、重复调用率、工具定义 token、耗时中位数和 P95。重复运行时同时报告单次通过率和同任务连续三次都通过的比例。样本较少时列出分子与分母。
4. **按结果决定后续投入。** 先消除 P0 的错误路径，再观察时间主要花在模型、工具、审批还是等待。若独立读取占比低，并发优化的回报有限。若选错工具比执行耗时更突出，优先调整描述、输入示例和发现方式。

配套阅读包括[上下文管理调研](agent-context-management-research.md)中的工具结果存储与配对，以及[记忆系统调研](agent-memory-research.md)中的工作区隔离。当前只验证了既有行为，没有改造后的性能数据。
