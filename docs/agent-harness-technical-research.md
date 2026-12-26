# Coding Agent Harness 技术调研与设计建议

公开资料检索于 2026-12-26，项目对照基于 `0b7deae`。范围包括开源源码、厂商技术文档和论文。源码说明机制怎样工作，论文说明该机制在指定任务和模型上的表现。本项目的收益需要独立验证。

**最值得借鉴的是 DeepSeek Harness 的请求边界、Pi 的可追溯压缩，以及 Claude Code 和 OpenClaw 的分层记忆。** 对这个项目，优先统一工具的实际执行入口，其次让任务状态能在压缩、重连和重启后重建，再让经过验证的经验主动进入后续任务。现有 Git 交付报告和 Harbor 评测可以直接用作证据来源。

## 1. 开源项目与产品实现

| 参考对象 | 具体机制 | 可借鉴的部分 |
| --- | --- | --- |
| **DeepSeek Harness** | 基于 Cordis 组合插件。每一步先固定模型选择和 `ToolStep`，请求重试沿用本步的工具与配置。会话以追加的类型化事件为事实来源，模型消息从事件投影出来。压缩和工具结果裁剪也记录事件，保留原始结果的引用。 | 给每一轮固定可见、可执行的工具集合。复用已有 `event_seq` 和 `events.jsonl`，先明确会话原始记录、压缩事件和模型输入的关系。 [架构](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) · [会话](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/session) · [压缩](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/compaction) · [持久化](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/persistence) |
| **Pi** | 会话文件保存可分支的 JSONL 条目。压缩条目记录摘要和 `firstKeptEntryId`，构造下次请求时从该边界保留近期消息。原始记录仍可供历史查询与导出。 | 用消息 ID 或工具批次 ID 确定压缩边界，保留原记录，便于查看摘要前的信息和比较不同压缩策略。 [源码仓库](https://github.com/earendil-works/pi) · [Sessions](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/sessions.md) · [Compaction](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/compaction.md) |
| **Codex App Server** | 用 thread、turn、item 组织会话、一次提交和具体的工具调用或消息。生命周期通过双向 JSON-RPC 通知客户端，执行审批也作为交互的一部分。 | 保留 Socket.IO 传输，先规范 `session_id`、`run_id`、`tool_use_id` 和事件序号的关系，让 Web、CLI、报告和离线评测共享事件含义。 [工程说明](https://openai.com/index/unlocking-the-codex-harness/) · [协议源码与文档](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md) |
| **OpenHands SDK** | 工具拆为类型化的动作、观察和执行器。工作区和执行环境有明确接口，工具结果和状态变更都是结构化事件。 | 让输入校验、授权、执行环境、超时、取消和输出截断都通过同一条路径。为本地和隔离执行保留一致工具契约。 [架构](https://docs.openhands.dev/sdk/arch/overview) · [源码](https://github.com/OpenHands/software-agent-sdk) · [论文](https://arxiv.org/abs/2511.03690) |
| **Claude Code 和 OpenClaw** | Claude Code 的 `CLAUDE.md` 提供显式指令，Auto Memory 以短索引配合按需加载的主题文件。OpenClaw 把稳定事实和每日笔记分开，支持压缩前的记忆刷新。 | 将仓库规则、临时笔记、已验证经验分开处理。少量注入索引，按需读详情。压缩前可以提取候选事实，验证通过的任务经验才进入长期可复用集合。 [Claude Code Memory](https://code.claude.com/docs/en/memory) · [OpenClaw Memory](https://docs.openclaw.ai/concepts/memory) · [OpenClaw 源码](https://github.com/openclaw/openclaw) |
| **LangGraph 与 Anthropic 长任务案例** | LangGraph 通过检查点和已完成节点的写入记录恢复状态。Anthropic 用可检查的进度、Git 历史、功能清单和每段验收跨越上下文窗口。 | 把当前目标、未完成验收和已提交的副作用放在显式检查点。程序恢复时重建状态，用户重连时补齐事件。 [LangGraph 持久化](https://docs.langchain.com/oss/python/langgraph/persistence) · [长任务案例](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents) |
| **SWE-agent 与 mini-SWE-agent** | SWE-agent 研究如何用面向模型的工具接口改善代码搜索、查看和编辑。mini-SWE-agent 提供以 Shell 为主的轻量基线。 | 保留项目现有的 `bash` profile 作为对照。给定相同模型与预算，逐项测量 `read_file`、结构化定位、受控编辑和测试反馈的作用。 [SWE-agent 源码](https://github.com/SWE-agent/SWE-agent) · [mini-SWE-agent](https://mini-swe-agent.com/latest/) |

### DeepSeek Harness 中最值得移植的三条设计

1. **同一次请求只有一份工具视图。** 工具描述和实际执行都来自本步固定的注册结果。原生 tool call、兼容解析、控制器触发的测试和子任务都通过执行入口校验各自的权限。工具注册在下一步才能生效，这样重试仍可解释。 [DeepSeek ToolStep 与请求生命周期](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md)
2. **历史记录和模型输入的关系可追溯。** 记录运行发生的事情，由它生成不同长度的模型输入。补一句摘要、裁掉过长输出或替换请求头时，记录对应的原事件 ID。用户查看原日志和模型使用压缩后的视图可以同时成立。 [DeepSeek Sessions](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/session) · [DeepSeek Compaction](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/compaction)
3. **组件有窄接口，配置有明确归属。** 首批建议只明确执行器、上下文构造和事件持久化三个边界。模型适配和 MCP 可沿现有注册路径演进。全量 Cordis 插件树适合需要独立装配多种产品的系统，项目当前一次替换一个边界更容易归因。 [DeepSeek 扩展接口](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/capability-seams.md)

## 2. 研究证据与可迁移范围

| 研究 | 结果或方法 | 对本项目的启发与边界 |
| --- | --- | --- |
| **SWE-agent，NeurIPS 2024** | 研究为软件工程任务设计的 Agent-Computer Interface，展示工具界面会影响模型行为和任务结果。 | 工具描述、输出窗口、行号、编辑失败提示与测试证据都应纳入实验。同一个工具换描述或返回结构也可能改变成功率。 [论文](https://arxiv.org/abs/2405.15793) |
| **Agentless** | 用定位、修复、补丁验证的显式流程处理仓库缺陷。 | 对边界清晰的 Issue 可以用“找文件和符号 → 改动 → 验证”作为简洁基线，再比较自由循环。对跨模块设计和含糊需求单独测。 [论文](https://arxiv.org/abs/2407.01489) |
| **Beyond the Model，2026 预印本** | ProgramBench 的消融中，工具注册和任务专用子 Agent 的改善较一致。通用子 Agent 和所测试的压缩策略在两种模型上有负收益，压缩分别降低 4.86 和 3.85 个百分点。 | 对现有 `task` 工具先做一个职责明确的只读定位或独立审阅角色，测试它的增量。结论适用于论文设置中的仓库级任务和模型。 [论文与消融](https://arxiv.org/html/2609.32459) |
| **Compact-Bench，2026 预印本** | 用长程 Coding Agent 的中间状态测量压缩后的续做。对照显示保留相关事实和完成原任务是两个不同指标，恢复过程还依赖工作进展。 | 压缩验收同时测目标、路径、约束、待完成动作的保留，以及恢复后是否做出正确补丁。跟踪重复读文件和重复执行测试。 [论文](https://arxiv.org/abs/2610.31710) · [源码](https://github.com/cai-jianfeng/compact-bench) |
| **CompactionBench，Microsoft Research，2026 预印本** | 在连续多轮软件演进任务上测重复压缩，保留可执行验收。提出异步渐进压缩，在后台准备细粒度摘要并保持稳定前缀，减少前台等待和缓存失效。 | 固定同一段真实任务和同一个压缩触发点。先比较原始截断、结构化状态、结构化状态加摘要三组。若压缩耗时或缓存失效占比高，再试后台摘要与前缀复用。 [研究页面](https://www.microsoft.com/en-us/research/publication/benchmarking-long-horizon-agent-context-compaction-with-compactionbench/) |
| **MemGPT 与 LongMemEval** | 前者用内外层存储控制有限模型上下文。后者把长程记忆拆为提取、多会话推理、时间关系、更新和拒判，并研究索引、检索、阅读的不同设计。 | 用跨轮修复 A 和 B 测试经验复用，同时设置新版项目覆盖旧经验、缺少证据和跨项目干扰。先测召回，再测补丁。LongMemEval 的原任务是聊天问答。 [MemGPT](https://arxiv.org/abs/2310.08560) · [LongMemEval 论文](https://arxiv.org/abs/2410.10813) · [题集与源码](https://github.com/xiaowu0162/LongMemEval) |
| **Agent Workflow Memory 与 2026 预算对照研究** | AWM 从以往行为归纳可复用流程，在 Web 导航基准上观察到收益。另一项研究在等预算的多个 Web 场景中发现，加入 Skill 或工作流记忆的整体收益并不稳定。 | 先验证一条真实工作流，比较相同总预算下的成功率、用量和重复执行。Web Agent 上的效果需要在代码任务重新验证。 [AWM](https://arxiv.org/abs/2409.07429) · [等预算研究](https://arxiv.org/abs/2606.15017) |

## 3. 对你的 Agent 逐系统给出的改造设计

| 系统 | 当前代码提供的基础 | 建议采用的设计与验收 |
| --- | --- | --- |
| **工具调用与权限** | `AgentLoop` 发送工具 schema，兼容原生和 XML 工具调用，按名称查 handler。审批清单与按轮暴露的工具由不同逻辑维护。 | 固定每轮工具注册视图，每项工具带参数 schema、允许的执行模式、副作用和权限要求。执行前统一校验，输出统一为状态、精简结果、诊断和产物引用。用模拟调用检查 Plan 拒绝持久写入、参数不合规、工具未启用、拒批、超时和取消。 [本地分派](../core/loop.py#L485) · [OpenHands 工具架构](https://docs.openhands.dev/sdk/arch/overview) · [Anthropic 工具设计](https://www.anthropic.com/research/writing-tools-for-agents) |
| **长期记忆** | SQLite 存放事实、经验、技能统计和会话快照。事实搜索以 `LIKE` 和最近访问排序，模型可主动写经验。handler 的记忆实例走模块全局。 | 先显式绑定项目作用域。一次验证得到的候选经验应包含适用条件、来源 run/commit、证据、更新时间和当前状态。新任务在首轮按同项目和相关性取少量候选，核对当前事实后使用。先用精确查询和文本检索测基线，语义检索作为独立实验。 [记忆实现](../components/memory_manager.py#L147) · [工具绑定](../tools/memory.py#L287) · [LongMemEval](https://arxiv.org/abs/2410.10813) |
| **上下文压缩** | 工具内容裁剪与 LLM 摘要并存，摘要边界按最近 6 条消息，轻量裁剪会修改消息内容。 | 按完整工具批次确定边界。结构化保存用户限制、目标、Git 基线、关键文件、已运行验证、未处理错误、下一步和剩余预算。大结果带产物引用，旧状态仍可查询。验证调用与结果配对、多次压缩后的约束保留、恢复后最终通过率。 [压缩代码](../components/compactor.py#L44) · [Pi 实现文档](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/compaction.md) |
| **任务状态与恢复** | SessionStore、Socket.IO 事件序号、运行报告、独立审查状态已有落点。 | 从已有事件中提取能改变状态的类型，持久化任务、工具和验证的开始、完成、取消与未知状态。长任务在完整工具批次或验证阶段结束时落检查点。重连补事件；重启确认工作区和已完成的副作用后续做。外部结果未知时查询原调用状态。 [运行生命周期](../api/run_lifecycle.py#L250) · [DeepSeek 持久化](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/persistence) |
| **代码检索与验证** | 已有 `grep`、Python AST 符号定位、文件读取以及失败反馈修复。 | 先把工具结果做成可直接操作的证据，返回命中文件、行范围、匹配原因和下一步可读取的区域。评测区分“检索器能召回”“模型确实使用”“最终补丁通过”。只有跨语言或语义定位失败成为瓶颈，再分别试 LSP 或混合检索。 [AST 定位](../components/code_lookup.py#L10) · [SWE-agent](https://arxiv.org/abs/2405.15793) · [Agentless](https://arxiv.org/abs/2407.01489) |
| **Skills 与经验沉淀** | 能列出 `SKILL.md` 描述并按名加载。 | 建议用一条经过验收的故障处理流程试做。规定触发条件、输入、步骤、工具、证据、退出条件和版本。检索只返回适合当前任务的简短说明，再按需加载。先有通过率与成本对照，再扩大技能库。 [SkillLoader](../components/skill_loader.py#L4) · [AWM](https://arxiv.org/abs/2409.07429) |
| **Subagent、MCP 与执行环境** | 已有 Explore 子 Agent、只读 GitHub MCP、A2A 审查、Git worktree 和进程取消。 | 给 Explore 明确的只读工具和执行预算，返回文件、行号及证据。A2A Review 继续以补丁和验收结果为输入。执行型 Agent 需要独立命令运行边界，worktree 担任改动隔离。把父子取消、权限和用量都纳入统一事件。 [子 Agent](../core/subagent.py#L29) · [MCP](../components/github_mcp.py#L206) · [OpenHands SDK](https://github.com/OpenHands/software-agent-sdk) |
| **评测、轨迹与可观测性** | Harbor 已有 `bash`、`files`、`full`、`subagent` profiles，交付报告保存 diff、命令和验证结果。 | 一次实验只改一个机制。记录模型与配置快照、工具、压缩、检索命中、验证终态、父子用量和失败归因。先用已有判分，外部互通时再增加 ATIF 导出。单次和重复尝试的通过率分开报告。 [本地评测](../evals/terminal_bench/README.md) · [ATIF RFC](https://github.com/harbor-framework/harbor/blob/main/rfcs/0001-trajectory-format.md) · [Anthropic 评测方法](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) |

### 记忆应在一个完整场景里验证

1. 任务 A 修复一个子系统，验证器确认测试通过。运行报告可生成一条候选经验，记录测试入口、适用模块、分支或版本条件，以及产物链接。
2. 新会话收到同项目任务 B，按任务和路径召回候选经验。模型看到的是一条带来源的建议，再根据当前目录、配置和测试入口检查它是否仍成立。仓库的明确规则、用户的当前要求和实时工具观察各有自己的权威来源。
3. 把 B 再分别放到测试入口已变更、同名模块位于其他项目、历史运行失败三种情形下。统计有效经验召回率、错误注入率、复用后验证通过率，以及每次请求增加的 Token。

这样的记忆系统能回答“记住了什么、为什么能信、什么时候过期、实际是否有用”。故障任务也能保留有来源的反例，例如某条验证命令在特定目录不成立。将这类反例和已验证的成功经验标记为不同状态。

## 4. 前三项实验与优先级

| 顺序 | 实验 | 观察什么 |
| --- | --- | --- |
| **1. 工具执行与真实任务基线** | 先冻结 8–12 个可独立验收的真实仓库任务。用同一模型对比 `bash` 和最小的结构化工具组。需要区分更多能力时沿用 `files`、`full`，随后只开关单个候选机制。 | 项目现有混合检索 A/B 有 16 个有效配对，但增强组实际未调用混合检索。因此同时报告工具采用、正确执行、产出相关证据、补丁验收四层指标。保留重复尝试方差、失败和环境异常。 [现有 A/B](../evals/results/search-ab-20261103-v2/comparison.md) |
| **2. 长任务继续执行** | 取几组已跨多轮工具调用的固定检查点。比较现有裁剪、完整工具批次加结构化状态、结构化状态加摘要。使用同一后续模型和剩余预算。 | 工具配对正确率、约束保留率、重复读取与命令次数、最终独立验收、Token 节省。至少覆盖待审批、失败待修和已编辑待测。 |
| **3. 验证型记忆** | 做一组同项目关联任务，并加入无关、已过期、缺乏证据和跨项目对照。对比关闭记忆、项目限定文本召回，再视失效原因增加语义检索。 | 相关记忆是否找得到、过期和无关记忆是否被抑制、工作完成率和每个成功任务的成本。把候选生成和召回产生的用量计入总预算。 |

优先顺序由仓库现状和实验可解释性决定。工具执行和真实任务基线可并行规划，任务状态与压缩为跨会话记忆提供可追溯证据。通用插件平台、全量向量索引和并行 Agent 团队可以等单项实验显示出对应需求后再评估。
