# Coding Agent 记忆系统调研与设计

公开资料检索于 2026-12-26。本文聚焦跨任务可复用的记忆，对照开源实现、论文和本仓库现状。

**推荐方案是项目级 SQLite 记忆，保存带来源、适用条件和版本的工程经验。** 在确切的时机提取候选，新任务只召回少量能核对的条目。第一类经验选模块的验证入口、工作目录和已知前置条件，效果由独立测试与复用成本衡量。

## 1. 开源实现怎样组织记忆

| 实现 | 怎样存、怎样用 | 对本项目的借鉴 |
| --- | --- | --- |
| **Engram（Gentleman-Programming）** | 面向 Coding Agent 的本地 SQLite＋FTS5 记忆，提供 CLI、MCP、HTTP 和 TUI。观察记录按项目等作用域管理，`topic_key` 表示会演进的同一个主题，修改和删除可在事务内验证项目归属。 | 这是与你现有结构最接近的参考。借鉴项目归属、稳定主题键、可搜索和可人工查看；沿用自己的 SQLite 和现有工具入口。 [仓库](https://github.com/Gentleman-Programming/engram) · [记忆核心设计](https://github.com/Gentleman-Programming/engram/blob/main/docs/codebase/memory-core.md) |
| **Mem0** | 论文从对话提取候选事实，先检索相关旧事实，再决定新增、更新、删除或跳过。基于 LoCoMo 评测会话记忆。 | 借鉴**写前找同主题，重复跳过，矛盾显式处理**。Coding Agent 有 Git 和测试证据，可用确定性规则约束覆盖条件。论文所述写入算法与开源 `main` 的具体实现应各自以相应版本为准。 [论文写入流程](https://arxiv.org/html/2504.19413) · [当前源码入口](https://github.com/mem0ai/mem0/blob/main/mem0/memory/main.py) |
| **MemGPT / Letta** | MemGPT 分层管理有限的模型上下文。Letta 的小型核心记忆块可常驻，可设为只读；其他内容可从外部记忆按需取回。 | 常驻部分适合少量稳定规则和用户明确指定的偏好，项目经验在匹配任务时取回。运行日志和长详情走引用。 [MemGPT 论文](https://arxiv.org/abs/2310.08560) · [Letta Memory Blocks](https://docs.letta.com/v1-sdk/memory/memory-blocks) |
| **Claude Code / OpenClaw** | Claude Code 以短索引配合按需读取的主题文件，并支持独立的仓库指令。OpenClaw 分稳定事实和每日笔记，支持关键词、向量或混合查询，也能在压缩前提醒保存值得保留的内容。 | 借鉴短索引、详情按需、用户可检查。将压缩前留存用于任务笔记。能进入长期复用的候选再根据来源与验证状态处理。 [Claude Code Memory](https://code.claude.com/docs/en/memory) · [OpenClaw 文档](https://docs.openclaw.ai/concepts/memory) · [OpenClaw 源码](https://github.com/openclaw/openclaw) |
| **Graphiti / Zep** | 增量写入时序知识图谱，保留事实在现实中何时成立，以及系统何时记录。事实被替代时仍可查询历史，支持关键词、语义和图检索。 | 首版借鉴**时间和有效性**。在 SQLite 里记录来源提交、适用条件、已替代关系和验证时间。当评测确认有跨实体、多跳依赖缺口时，再考虑图谱。 [Graphiti 源码](https://github.com/getzep/graphiti) · [Zep 论文](https://arxiv.org/abs/2501.13956) |
| **Hindsight** | 提供 `retain`、`recall`、`reflect`，组织客观事实、Agent 经验和归纳信息，支持多种检索。论文主要用长程对话记忆基准验证。 | 借鉴**证据与归纳结论分开**。退出码和测试报告是可引用的观察；从几次运行总结得到的经验是可修订的判断。 [开源实现](https://github.com/hindsightai/hindsight) · [论文](https://arxiv.org/abs/2512.12818) |
| **DeepSeek Harness 及社区记忆插件** | 官方会话子系统用追加式事件还原会话历史。社区 `dsh-memory` 插件在工作区内保存可搜索、可删除的跨会话事实，并限制注入量。 | 让现有运行日志提供证据，记忆作为可替换服务。用后续独立任务验收经验召回。 [DeepSeek Sessions](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/session) · [社区插件](https://github.com/guntur-d/dsh-memory) |

## 2. 论文对 Coding Agent 有哪些直接结论

**VibeMemBench** 使用 111 个真实仓库目标任务和 3,634 条历史轨迹，以可执行测试判定修复。先用参考模型筛选并冻结经验，迁移到其他五个模型后有四个得到小幅正向点估计，区间均包含零。四套现有记忆系统和模型形成的 12 种组合里，**11 种未超过相同设置下的无记忆基线**。论文通过消融将其中一个主要问题定位到注入轨迹的体量。它说明项目应先验证一条高质量、短而可用的经验，再验证自动系统能否稳定产生与召回它。 [VibeMemBench](https://arxiv.org/html/2609.23570)

**MemDev-Bench** 将目标任务与同仓库更早的任务关联，区分强相关、弱相关和无关。论文观察到记忆可以改善细粒度定位和编辑，也会让原本能解决的任务失败，常见原因是 Agent 直接沿用旧解法。历史轨迹也揭示了压缩经验容易漏掉的过程信息。因此一条经验最好同时保留找到答案的路径、适用前提、当时实际验过什么，以及可按需查看的依据。 [MemDev-Bench](https://arxiv.org/html/2610.27524)

**ReasoningBank** 研究怎样从成功和失败轨迹中提炼可迁移策略，覆盖网页和软件工程任务。可借鉴的是把可复用的条件和做法提取出来，失败经验保留原始证据和触发条件。该研究也探索了增加测试时计算的收益，因此项目做对照时要计入额外模型调用。 [ReasoningBank](https://arxiv.org/html/2509.25140)

**LongMemEval / MemoryAgentBench** 提供召回、跨会话、更新、时间、拒判和选择性遗忘等测法。用这些维度做组件测试。Coding Agent 的主结果另外由真实补丁验收决定。额外的同预算 Web Agent 研究也观察到记忆和 Skill 收益不稳定，因此应同时报告效果、成本和方差。 [LongMemEval](https://arxiv.org/abs/2410.10813) · [MemoryAgentBench](https://arxiv.org/abs/2507.05257) · [同预算研究](https://arxiv.org/abs/2606.15017)

## 3. 现有实现与建议的第一版

现有 `MemoryManager` 已有按工作区持久化的 SQLite、事实和经验表与查询工具。`facts` 以 `(category, key)` 覆盖，查询用 `LIKE`，经验成功状态可由调用者提供。Web 主流程主要由模型主动加载和使用记忆；`tools/memory.py` 通过模块全局取 manager，之前复核过重新绑定工作区会影响早先取得的 handler。 [存储与检索](../components/memory_manager.py#L147) · [全局绑定](../tools/memory.py#L9) · [Web 按需加载](../api/agent_core.py#L182)

### 存哪些东西

| 信息 | 真正的来源 | 怎样进入模型上下文 |
| --- | --- | --- |
| 仓库规则、授权和当前要求 | 仓库规则文件、配置、当前用户输入、宿主执行策略 | 由相应规则入口提供，记忆可引用规则的路径。 |
| 当前任务状态 | 当次 run 的事件、文件改动、待做计划和验证结果 | 用于当前会话与恢复。大输出按事件 ID 或报告引用展开。 |
| 跨会话工程经验 | 已完成的验证、可复现失败、经过核对的用户确认 | SQLite 存短条目，仅在相关且适用时注入。 |

首版经验可以围绕一个主题建记录。最低需要有**作用域、主题键、内容、适用条件、来源、状态**。例如 `api/verification` 是主题键，内容是测试入口和运行目录，适用条件是文件仍存在且项目配置匹配。来源指向 run、Git 提交、具体命令事件和验证状态。来源提交用于追溯，当前提交可以通过适用条件证明经验仍有效。

建议状态包括候选、已验证、已替代和失效。不同分支或测试配置下都成立的结论保留各自条件，遇到确实冲突的新版本才替代旧记忆。用户删除时同步排除查询索引和缓存，查询接口可以查看当前条目、来源和实际召回原因。

### 何时写、何时读

1. **写入时机。** 任务结束后由宿主读取运行报告。先选可复用的验证信息，候选的命令、工作目录和结论要能回指事件。运行失败可以记录有明确证据的反例，例如在哪个目录运行某测试会得到可复现错误。归因不确定的记录保留候选身份。
2. **写入判断。** 先按工作区和主题找已有条目。完全重复就跳过；兼容内容按证据补充；观察范围发生变化时建立新版本；互相冲突或证据不足时等待复核。模型可以帮忙提炼描述，是否符合验证证据由宿主控制。
3. **召回。** 先限制项目与适用范围，再从问题、文件路径、符号和错误关键词进行匹配。按相关性和有效性排序，每轮只注入少量满足条件的经验，详情通过引用读取。首版可以试最多 3 条和固定的总输入预算，再用测量调整。没有合适经验时记录空结果。
4. **使用时核对。** 当前仓库的观察优先。Agent 使用历史命令前查看现有测试入口，用入口或配置变化判断经验是否失效。测试断言失败作为当前任务的验收证据。历史经验作为参考数据，工具权限仍由执行策略决定。记录候选、过滤原因、真正注入的记录、是否使用和最终验收结果。

### 保留 SQLite，先做可测的检索

从现有精确查询、模块路径和关键词匹配开始，独立衡量检索。Engram 的 FTS5 是合适的候选，但需要实测当前项目的中英混合查询。在本机 SQLite 3.49.1 的一个内存样例中，`unicode61` 未命中无空格文本内的“会话隔离”，`trigram` 可以命中该四字短语，两个分词器都未在该样例中命中两字“会话”。SQLite 文档也说明 trigram 的全文查询对少于三个 Unicode 字符的子串有边界。可保留短词与精确路径回退，并先用实际任务关键词判断是否值得上更复杂的分词、向量或混合排序。 [SQLite FTS5 文档](https://www.sqlite.org/fts5.html#the_trigram_tokenizer)

### 插件化的最小边界

宿主按工作区绑定一个可替换的记忆服务。首个实现继续使用 SQLite。现有工具调用这个服务，运行结束后的候选提取器也调用同一服务。从工具查不到记忆时返回空结果，从服务异常时标注不可用，代码任务仍能执行。首版把存储和召回策略区分开，便于用同一批记录比较精确搜索、FTS5 或混合召回。用户可查询、查看来源和删除，运行报告可关联本次实际使用的记忆 ID。

## 4. 怎么判断记忆真的有用

**先测一条正确经验有没有用，再测系统能否自己找到它。** 用现有真实仓库评测入口，固定按 commit 排序的任务组。任务 A 真实修复并产出一个可验证经验，后续任务 B 使用同项目另一个真实 Issue。只允许更早任务进入历史。目标任务金标准补丁、隐藏验收数据和后来的修复轨迹留在评测侧。 [真实仓库评测入口](../evals/README.md#L52) · [VibeMemBench 方法](https://arxiv.org/html/2609.23570)

| 组别 | 给模型什么 | 回答的问题 |
| --- | --- | --- |
| **A · 关闭记忆** | 同仓库快照、同工具和同等预算 | 没有记忆时能做成多少。 |
| **B · 人工核对的历史经验** | 只给从历史验证产物中整理的短条目，不给目标解 | 这些历史经验在当前任务上有没有价值。 |
| **C · 现有按需工具** | 保持 `memory_search`、`memory_recall` 等主动调用 | 原有实现的采用率和实际收益怎样。 |
| **D · 限定范围的主动召回** | 首轮检索同项目的有效经验，提供与 B 相近的注入预算 | 自动提取、检索及适用校验能否接近人工核对组。 |

题单包含同模块强相关、同项目弱相关、无关记录、旧流程被替代、以及不同项目有同名文件几类。最小先导可以跑一对 A/B 任务验证流程。正式比较前冻结题单和记忆来源，重复若干次并逐题报结果。计入生成候选、embedding、查询、额外模型输入和最终推理的时间及用量；一次性历史构建成本单独列出，便于估算在多次使用中的摊销。

按三层检查成效：

- **正确性**。跨工作区命中应为零。旧记录被替代或删除后不可再被注入。来源可定位，重复写入给出一致的有效条目。
- **检索与使用**。报告有效记录的 Recall@K、错误或过期注入率、空召回合理性、实际使用率，以及单次额外输入长度。B 有收益而 D 无收益时，沿候选提取、索引、排序、有效性过滤和使用行为逐段定位。
- **任务收益**。报告独立测试通过数、相对 A 的新通过和回归数、重复搜索和工具次数、运行耗时、Token。B 和 D 都无收益时，先检验经验类型和题目相关性，再决定是否继续扩展记忆。

第一版的范围是一个 SQLite 记忆服务、一个可验证的经验类型和一组跨会话对照。它可以证明项目已具备提取、检索、版本与适用性管理、记忆查询和真实任务验收的基础，再用数据决定是否引入图谱、跨项目共享和模型反思。

## 5. Claude Code、ChatGPT、DeepSeek、Kimi、MiniMax 的实际设计

依据厂商文档与公开源码。按对话语境把 Cloud Code 解释为 Claude Code，把 DealSync 优先解释为 DeepSeek。字面名称也查到汽车经销商用的 DealSync，它通过授权的只读 MCP 把业务记录提供给助手查询。 [DealSync MCP](https://www.dealsyncsoftware.org/mcp)

| 产品 | 怎样写入和召回 | 怎样管理与哪些实现可确认 |
| --- | --- | --- |
| **Claude Code** | `CLAUDE.md` 放显式指令。Auto Memory 运行时写项目级 Markdown，记录用户、反馈、项目及外部参考。启动读取 `MEMORY.md` 索引前 200 行或 25 KB，先到的限制生效。正文用普通文件工具按需读取。同一 Git 仓库的 worktree 默认共享。 | `/memory` 可查看、编辑、删除和控制开关。文件和加载规则在官方文档中明确。特别值得借鉴的是记录用户纠正与项目决策，能直接从当前代码读到的内容留给代码工具。 [Claude Code Memory](https://code.claude.com/docs/en/memory) |
| **ChatGPT** | 旧版有显式保存项和从过去聊天提取的上下文。OpenAI 披露改进版使用 Dreaming 在后台综合多段聊天、更新记忆，摘要可供查看。回答会按需参考相关个人上下文，部分界面显示来源。 | 可以更正、删除、调整记忆设置。项目专属记忆可限制上下文范围。旧版独立记忆和原始聊天有各自的删除操作。公开资料确认后台综合、来源与控制面，存储引擎和召回排序的实现细节未披露。 [Dreaming](https://openai.com/index/chatgpt-memory-dreaming/) · [记忆控制与来源](https://help.openai.com/en/articles/8590148-memory-in-chatgpt) · [项目记忆](https://help.openai.com/en/articles/10169521-projects-in-chatgpt) |
| **DeepSeek** | App 公布跨端聊天历史同步。`/chat/completions` 由客户端重传对话。官方 Harness 可通过会话事件恢复交互，另外给出 Memorix、MCP Reference Memory 和 Engram 的外接示例，示例记忆服务默认关闭。 | 公开资料能核实 App、API、Harness 各自的边界。接入示例由外部记忆服务管理持久化和项目归属，Harness 暴露记忆工具。App 的跨新会话自动个性化架构未从所查官方资料确认。 [DeepSeek App](https://www.deepseek.com/en/news/deepseek-app/) · [API 多轮](https://api-docs.deepseek.com/guides/multi_round_chat/) · [Harness Sessions](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/session) · [Harness MCP Memory](https://deepseek-harness.github.io/deepseek-harness/en/guide/mcp-memory) |
| **Kimi** | 网页/App 官方说明可参考已保存的记忆文件和过往会话。既能听取用户明确的记住要求，也能在新会话开启后自动整理旧对话。相关时使用，使用后在回答末尾显示引用。 | 账号下有个人和项目两个记忆页签，可编辑、删除、导入导出。项目指令、文件和记忆各有入口。后台存储和排序细节未披露。独立的 Kimi Code CLI 公开实现包括按工作目录存放会话、`wire.jsonl` 事件恢复和压缩。 [Kimi 记忆](https://www.kimi.com/help/features/memory-space) · [Kimi 项目](https://www.kimi.com/help/features/project) · [Kimi Code 会话](https://www.kimi.com/code/docs/en/kimi-code-cli/guides/sessions.html) |
| **MiniMax** | 开源 **MiniMax Code Memory V2** 有捕获、整理、召回三段。合资格会话可提取成 `sessions/<id>.md`，再整理出 `MEMORY.md` 索引和 `memory_summary.md`。合资格新回合可加载摘要，并通过工具搜索和阅读详情。SQLite 表记录作用域及会话状态。 | 写入与召回分别控制，并受运行模式、版本、配置和会话资格约束。审阅的 V2 策略把可解析会话映射到一个本地全局记忆作用域，项目名等保留作注解。官方 MiniMax Agent Team 另公开了 Agent 自身经验、直接通知和共享白板的设计。开源 Mini-Agent 示例则通过工具读写工作区 JSON 笔记。 [MiniMax Code 文件存储](https://github.com/MiniMax-AI/minimax-code/blob/main/packages/local-runtime-v2/src/service/memory-system/adapters/file-store.ts) · [召回](https://github.com/MiniMax-AI/minimax-code/blob/main/packages/local-runtime-v2/src/service/memory-system/orchestration/recall-service.ts) · [作用域](https://github.com/MiniMax-AI/minimax-code/blob/main/packages/local-runtime-v2/src/service/memory-system/policies/access-policy.ts) · [Agent Team](https://www.minimax.cn/blog/minimax-agent-team-long-running-1779893521) · [Mini-Agent 笔记](https://github.com/MiniMax-AI/Mini-Agent/blob/main/mini_agent/tools/note_tool.py) |

对本项目，Claude Code 提供短索引和详情按需的参考，ChatGPT 和 Kimi 提供“为什么用到这条记忆”和人工更正的参考，DeepSeek 提供内置会话恢复与可插拔记忆服务的参考，MiniMax Code 提供捕获、整理、召回三个可独立观测阶段的参考。第一版可把**项目限定、任务验收后的经验提取、带来源的召回、人工更正与失效**串起来。 [本项目第一版方案](#3-现有实现与建议的第一版)
