# Coding Agent 调研、岗位 JD 与项目改造路线

调研于 2026-12-26，仓库基线为 `0b7deae`。产品对照基于公开文档和源码。岗位表整理公开 JD 的职责和要求，保留原文入口，投递状态以企业招聘页面为准。

建议将项目定位为**面向真实 Git 仓库、可验证交付的 Coding Agent Harness**。现有项目适合展示从需求理解到可复核补丁的完整链路。最值得强化的三个能力是统一工具执行策略、真实任务评测、跨会话记忆复用。优先参考百度 Harness、阿里 Qoder 和字节 TRAE 的岗位来决定改造内容。

## 1. 主流 Agent 的设计取舍

| Agent | 公开设计与特点 | 对本项目的启发 |
| --- | --- | --- |
| **OpenAI Codex** | App Server 把交互建模为 thread、turn、item，以双向 JSON-RPC 向多个客户端提供流式事件、审批和会话操作。公开文档区分文件系统与网络权限、用户审批。OpenAI 的工程案例强调让 Agent 能读清仓库、检查结果并收到可操作反馈。 | 用 `run_id` 和现有事件序号扩展持久化任务轨迹，定义审批、取消和重连语义。把基本验证规则放在仓库里，再由执行边界强制落实。 [App Server](https://openai.com/index/unlocking-the-codex-harness/) · [审批与安全](https://learn.chatgpt.com/docs/agent-approvals-security) · [Harness 工程案例](https://openai.com/index/harness-engineering/) |
| **Anthropic Claude Code** | `CLAUDE.md` 承载显式项目指令，Auto Memory 持久化经验并按需读取主题文件。Skills 按需展开，子 Agent 可单独配置上下文与工具。Hooks 在工具调用前后等生命周期节点运行，可执行确定性校验。 | 分别管理项目规则、任务检查点和跨任务经验。以固定的执行前后接口挂接审批、验证、事件和记忆候选提取。 [Memory](https://code.claude.com/docs/en/memory) · [Hooks](https://code.claude.com/docs/en/hooks) · [Subagents](https://code.claude.com/docs/en/sub-agents) |
| **DeepSeek Harness** | DeepSeek 官方开源项目。基于 Cordis，模型适配、工具注册、会话日志、Agent 循环均可由插件贡献或替换。Profiles 组合不同部署，提供类型化事件和有生命周期的插件注册。 | 先明确工具注册、模型适配、事件持久化这三个接口。特别值得借鉴的是同一轮使用固定工具版本和配置，后续替换更容易回归验证。 [官方架构](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) · [会话子系统](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/session.md) |
| **OpenCode** | 多模型、内置 Build/Plan Agent，并能将语言服务器诊断带入编辑链路。 | 用当前 Python AST 与文本检索做基线。有跨语言题覆盖之后，优先试语言服务器诊断或跳转，并测量对实际补丁的影响。 [Agent 配置](https://opencode.ai/v1/docs/agents/) · [LSP](https://opencode.ai/v1/docs/lsp/) |
| **mini-SWE-agent** | 用简洁的终端交互代理跑软件工程基准，模型与执行环境可替换。适合隔离模型和 Harness 的影响。 | 直接用项目现有 `bash` 工具组做内部基线。同模型、同任务、同预算下测试 `files`、`full` 的价值。 [官方文档](https://mini-swe-agent.com/latest/) · [项目源码](https://github.com/SWE-agent/mini-swe-agent) |
| **Qoder** | 有全局和项目记忆管理，用户可查看、开关及清除记忆。Repo Wiki 提供从代码生成的项目知识。 | 给项目经验提供来源、适用版本和删除入口。代码位置与依赖以当前仓库为准，持久记忆保存可验证的决策与经验。 [Memory](https://docs.qoder.com/qoder/memory) · [Repo Wiki](https://docs.qoder.com/qoder/repo-wiki) |

国内产品还可参考百度 Comate 的基于 `plan.md` 继续任务和角色工具边界、字节 TRAE SOLO 的需求到测试预览流程、腾讯 CodeBuddy 将编码能力暴露为 SDK 的方式。快手公开披露了从 CodeFlicker 向 MyFlicker 的场景扩展，可用于理解工具如何进入团队工作流。 [Comate Agents](https://comate.baidu.com/docs/IDE%E5%8A%9F%E8%83%BD/%E6%99%BA%E8%83%BD%E4%BD%93/Agents/) · [TRAE SOLO](https://docs.trae.cn/ide_solo-mode) · [CodeBuddy SDK](https://www.codebuddy.cn/docs/cli/sdk) · [快手财报](https://ir.kuaishou.com/zh-hans/node/11461/pdf#page=2)

## 2. 五家公司公开 JD 与作品集映射

| 公司和岗位 | JD 摘要 | 最适合展示的证据 | 来源 |
| --- | --- | --- | --- |
| **百度 · Agent Harness 研发工程师 J100779，校招，上海** | 状态管理、执行约束、沙箱、反馈闭环、上下文交接和压缩。要求理解 Agent 范式、能分析长任务执行问题。 | 用一条长任务展示压缩前后约束保留、执行策略决策、真实命令和独立验收。 | [百度官网](https://talent.baidu.com/jobs/detail/GRADUATE/74d83772-1bd0-42b9-8cc5-69eb45696b62) |
| **百度 · 伐谋 Agent Harness 相关实习** | 工具、记忆、多 Agent、状态流转、Skill 契约、评测回归，兼顾成本与时延。Python 为主，TypeScript 是加分项。 | 工具执行与状态机、经过验证的 Skill、同预算消融与失败归因。 | [百度官网](https://talent.baidu.com/jobs/detail/INTERN/162291c8-43e8-4cc0-9c96-3fb0a7ebb720) |
| **快手 · AI Agent 全栈工程师，社招，北京** | LLM、RAG、Workflow、Tool Calling，覆盖前后端、服务接口和端到端上线。该社招样本要求 3–5 年经验，熟悉 TypeScript / Node.js。 | React 工作台的执行流、审批、重连、验证和报告。现有 Python 后端证明服务端设计能力，语言匹配另按岗位要求判断。 | [如约见收录](https://www.ruyuejian.com/job/cb66d876-41bb-4659-ac09-f599ce60e447) · [校招同类方向](https://jobs.ultraai.site/jobs/kuaishou_campus/campus:13836) |
| **快手 · AI Agent 算法专家，社招** | 规划、工具、长短期记忆、长链任务和多 Agent，重视工具使用评测、长任务评测与轨迹数据。该样本要求硕士及深度学习基础。 | 有标注的轨迹、工具失败归因，以及记忆和工具策略的 A/B 结果。 | [职先机收录](https://jobs.ultraai.site/jobs/kuaishou/30749) |
| **腾讯 · Agent 开发工程师 R108051-1，社招** | 企业知识、RAG、记忆、MCP、人机协作与多 Agent，同时看 CI/CD、权限、数据隔离、可观测和恢复。样本要求本科、通常 5 年以上研发经验。 | GitHub MCP 最小权限、可审计的执行策略、自动测试、重连与审查任务恢复。 | [腾讯招聘 Workday](https://tencent.wd1.myworkdayjobs.com/zh-CN/Tencent_Careers/job/Agent_R108051-1) |
| **腾讯 · WorkBuddy Enterprise / CodeBuddy 方向，社招** | 企业全栈、专享部署架构、推理资源、线上质量及企业隔离。样本要求 3 年以上全栈经验，Agent 编排和工具集成属于加分能力。 | 从前端审批到后端策略的链路，带运行关联 ID 的审计和隔离测试。 | [腾讯官网](https://careers.tencent.com/jobdesc.html?postId=2074756587444158464) |
| **阿里 · Qoder AI Agent 研发工程师（Harness），杭州** | 真实仓库的理解、定位、修改、调试和测试，长任务上下文与记忆，Subagent 协作，以及轨迹归因和对照实验。Python、TypeScript、Go 均在列。 | 仓库级 Issue 修复、行号证据、外部验证器分数、子 Agent 的边界和结果引用。 | [阿里官网入口](https://talent.alibaba.com/off-campus/position-detail?positionId=100004083014) · [Attention Head JD](https://attentionhead.ai/jobs/ab-alibaba-100004083014) |
| **阿里 · Accio Work AI Agent Harness 工程师，杭州** | 会话、执行引擎、工具、工作区与 VM，理解 WebSocket、异步事件流、权限和沙箱，建设性能评测与降级。 | CLI 与 Web 共用执行策略、可中止任务、事件恢复、运行隔离以及失败记录。 | [Attention Head JD](https://attentionhead.ai/jobs/ab-alibaba-100049220001) |
| **阿里 · 千问大模型应用算法工程师（Agent），北京** | Harness、评测、人机协同和技能复用，把任务、反馈和失败案例沉淀为经验并验证收益。样本要求硕士与 3 年以上算法或 Agent 落地经验。 | 做一个可追溯的 `验证报告 → 经验候选 → 跨会话召回 → 评测` 闭环。 | [阿里官网入口](https://talent.alibaba.com/off-campus/position-detail?positionId=7000011004) · [Attention Head JD](https://attentionhead.ai/jobs/ab-alibaba-7000011004) |
| **字节 · TRAE Coding Agent 开发工程师，社招，杭州** | Coding Agent、CLI、Harness 与模型协同，关注上下文、记忆和自进化。JD 列举 Rust、Go、TypeScript、Java，Rust 经验加分。 | 可复现 CLI，压缩和工具选择实验，真实仓库修复能力。 | [职先机 JD 及官网入口](https://jobs.ultraai.site/jobs/bytedance/7650107049875228981) |
| **字节 · Agent 研发工程师（评测方向）A133341B，校招** | 企业 Agent 工程及评测，涉及工具调用、规划、记忆、上下文、可观测与后端可靠性。该样本面向 2027 届。 | 逐题报告、运行轨迹、幂等重试与故障分类，以及真实验收与离线回放的清晰统计口径。 | [字节校园招聘](https://careers.larksuite.com/campus/position/7680195455762254085/detail?recomId=a7fce692-fa05-11f1-8e3a-00163e3557f6&sourceJobId=7667885791859837237) · [如约见收录](https://www.ruyuejian.com/job/8cd40ef5-f646-4163-8284-e2b3c3b4671b) |

这些是团队和岗位样本。快手条目和 TRAE 社招正文来自招聘平台，阿里官网入口本次可识别标题，正文以平台收录为依据。样本里的学历、届别、年限、语言和训练基础属于各岗位的独立条件。当前项目与 **Coding Agent / Harness 研发** 的重合度最高。企业 Agent 工程侧重权限隔离、恢复和部署，Agent 算法侧还要求数据构建、实验设计，部分岗位要求训练经验。

## 3. 代码审查与项目差距

| 系统 | 已有实现 | 具体差距与优化 |
| --- | --- | --- |
| **长期记忆** | SQLite 按项目目录持久化，已有 facts、experiences、skills、context snapshots。LLM 可用记忆工具读写。 | `create_handlers()` 将实例挂在模块全局，工具归属依赖最近的初始化。事实按 `(category, key)` 覆盖，查询以 `LIKE` 和最近访问排序，来源默认 `agent`，经验成功标签可由调用者直接指定。改为显式绑定项目和运行作用域，引入来源引用、更新/过期和审核状态，由可信验证产物产生经验候选。 [MemoryManager](../components/memory_manager.py#L146) · [工具绑定](../tools/memory.py#L287) |
| **上下文与压缩** | 历史工具输入裁剪、工具输出裁剪、LLM 摘要及 transcript。 | `microcompact()` 原地裁剪。`auto_compact()` 按最近 6 条消息切分，可能把工具结果与对应调用分开。压缩前留存的 transcript 也可能已经裁剪。把持久化原始记录与模型输入视图分开，按完整工具批次压缩，保留任务目标、限制、已验证事实和下一步。 [压缩实现](../components/compactor.py#L44) |
| **工具发现与执行** | 核心工具、分类按需暴露、原生工具协议与 XML 兼容、GitHub MCP 只读发现、文件路径约束、命令取消。 | 展示给模型的工具、实际 handler 和审批使用不同的清单。Plan 过滤发送的 schema，执行时仍需要独立的工具权限判断。将注册和执行归到一个入口，校验本轮工具、输入 schema、副作用、审批、超时和预算，事件统一记录结果与失败原因。 [主循环](../core/loop.py#L485) · [执行分派](../core/loop.py#L708) · [审批](../api/callbacks.py#L37) · [GitHub MCP](../components/github_mcp.py#L206) |
| **隔离与子 Agent** | 工作区路径检查、Git worktree、进程级取消、子 Agent、后台任务。 | worktree 隔离改动。命令仍由宿主进程启动，需独立的命令运行隔离。Explore 同时获得 `bash`，子 Agent 调用走自己的循环，需要继承工具权限、预算和审计。优先让只读 Agent 使用明确的只读工具，执行型任务用受限 runner，并验证取消覆盖子任务。 [命令 runner](../components/command_runner.py#L181) · [Subagent](../core/subagent.py#L29) · [项目边界](../README.md) |
| **恢复与可观测性** | 请求幂等、运行归属、会话快照、运行事件与交付报告。A2A 有独立审查、可查询任务、补丁版本检查。 | Web 重连能恢复视图，A2A 能查询原审查任务。主 Agent 的跨进程继续执行需要明确持久化边界。先落盘审批、外部调用和工具结果，再把恢复策略限定为从安全检查点继续。将模型、压缩、工具、验证和审查关联到同一次运行。 [会话存储](../components/session_store.py#L81) · [运行生命周期](../api/run_lifecycle.py#L250) · [交付报告](../components/run_report.py#L477) · [A2A 客户端](../components/a2a_review.py#L59) |
| **技能与代码检索** | `SKILL.md` 按名加载，Python AST 定位与文本引用候选，评测侧已有混合检索。 | Skill 可补版本、输入/输出和验证条件，先围绕一个真实工作流。保留 `grep`、AST 与文件读写，区分检索召回、模型调用率和最终补丁得分。 [SkillLoader](../components/skill_loader.py#L4) · [定位工具](../tools/base.py#L159) |
| **模型适配与资源计量** | 支持 Ollama、DeepSeek、Kimi 等 Anthropic Messages 兼容接口。主循环有请求预算、实际 usage 和文字工具调用兼容路径。 | 给每个候选模型做原生工具调用、无效参数和流中断的契约检查。将原生调用与兼容解析分别计数。主循环、压缩、子 Agent 和外部审查分别记录实际用量与缺失值，明确缓存 Token 计量口径后再做成本比较。 [供应商配置](../components/config.py#L8) · [调用分派](../core/loop.py#L584) · [评测计量说明](../evals/terminal_bench/README.md) |

用临时目录和模拟响应复核了两处行为。初始化第二个工作区的记忆工具后，先前取得的第一个工作区读取 handler 返回了第二个工作区的值。在跨越最近六条消息边界的样例里，压缩保留了工具结果，对应的调用已经进入摘要。这两项可以直接作为改造回归用例。

已有评测值得保留其边界。`qwen2.5:3b` 的混合检索对照完成 32 次运行、16 个有效配对，定位 A/B 各 0/12，修复各 0/4，B 组实际调用混合检索 0 次。它解释了当时的工具采用问题，检索方法的实际收益仍待测。离线回放用预置补丁，Git 中保留的 Harbor `hello-world` 记录使用 Oracle。两者都用于验证链路，真实仓库模型表现仍需另报。 [搜索 A/B](../evals/results/search-ab-20261103-v2/comparison.md) · [评测说明](../evals/README.md) · [Oracle 记录](../jobs/2026-12-08__18-16-56/hello-world__YgaEsaR/result.json)

本次在临时环境复跑了预置补丁回放，评分链路 20/20 通过。Windows Python 3.13 测试在启用 UTF-8 后通过 322 项、失败 48 项，复核确认其中包含 POSIX 命令与可执行脚本、符号链接权限、路径分隔符和 CRLF 检出差异。在 WSL Ubuntu 的干净仓库快照上，重跑文件列举、代码定位、自建评分器和题集四个测试文件，60 项通过。Linux 完整依赖下载未完成，本次 Linux 结论限于这四个文件。 [CI 配置](../.github/workflows/ci.yml#L9)

## 4. 改造顺序与验收条件

| 优先级 | 改造 | 可以演示和检查的结果 |
| --- | --- | --- |
| **P0 · 工具策略与执行隔离** | 让 CLI、Web、子 Agent、后台任务共用执行策略。按每轮实际启用工具和副作用校验调用。给终端工具接入受限 runner，分离工作目录可写范围、网络和凭据，保留父子任务的取消与审批。 | 只读规划不产生持久操作。未启用工具和不符合 schema 的参数在执行前被拒绝。子任务权限与预算可追溯。隔离测试验证工作区、网络和凭据边界，日志只保留脱敏摘要。 |
| **P0 · 冻结并跑真实仓库基线** | 先固定 8–12 个带原始 Issue、base commit、公开验证和独立验收的 Python 任务，利用现有本地 Git manifest 或 Harbor。以能稳定原生调用工具的模型，在同一环境和预算下配对跑 `bash` 与 `full`，逐题保留 trace 和失败。 | 主指标用独立验收通过数和分母，同时报告环境异常、有效工具调用、定位命中、P50/P95 耗时、Token 及每个成功任务的成本。样本小就给出逐题结果。先确认工具可用、被调用、返回相关证据，再解释是否改善通过率。 [已有任务接口](../evals/repo_manifest.example.json) · [Harbor 接入](../evals/terminal_bench/README.md) |
| **P1 · 跨会话记忆** | 保留 SQLite。运行确认通过后，提取候选经验，记录仓库、来源 run/commit、验证依据、适用条件和更新时间。启动新任务时按项目、相关性及预算召回少量记录。精确条件和文本检索先行，语义召回用评测决定。 | 做有关联的成对任务。首轮验证通过后，新会话有机会复用经验。覆盖冲突、过期、跨项目、删除和无关提示。比较记忆开关下的独立验收、命中率、无关注入率和额外 Token。 |
| **P1 · 压缩与安全检查点** | 为待完成目标、已批准操作、未完成工具批次、验收条件和预算定义结构化状态。将完整事件与模型上下文分离。重启后从已完成的检查点恢复，先查询外部任务或校验工作区再继续。 | 用人为触发截断、掉线和进程重启的回归演示，检查工具调用与结果始终配对、用户约束保留。已确认完成的写入直接复用结果，状态不明的外部写入先查询或交由用户核对。 |
| **P2 · 可复用的研发工作流** | 用一个真实 GitHub Issue 串起只读 MCP、定位、补丁、验收、独立审查和一条被复用的经验。对比单 Agent 与只读 Explore 或 A2A Review 的收益。 | 一个可运行的 CLI 命令、一段约两分钟的演示、一份真实交付报告和一份配对评测。报告清楚展示哪些 API、工具、模型和验证参与了交付。 |

第一轮可以把范围控制在统一执行策略、真实仓库基线和一种可验证经验上。向量库、通用插件市场、多语言索引以及多 Agent 并行都已有明确的后续验证路径，等当前基线出现对应瓶颈再评估投入。

第一条经验可以选“如何验证这个子系统”。在修复 A 中，记录通过的测试入口、适用目录、提交与报告引用。新会话修复相邻模块 B 时召回这一条，先核对当前仓库中的测试入口，再验证补丁。另挑一个不相关任务和一个已变更测试入口的版本，分别检查无关记忆是否被过滤、旧经验是否会失效。

## 5. 求职材料写法

**可验证交付的 Coding Agent Harness（Python / TypeScript）**

- 自研 Agent Loop，支持流式工具调用、动态工具加载、过程取消及运行预算。通过失败日志驱动有限轮次的自动修复，输出真实命令退出码、Git diff 和结构化交付报告。
- 以只读 GitHub MCP 注入 Issue / PR 上下文，使用独立 A2A 服务执行补丁审查，记录远端任务 ID、取消状态及审查结果的补丁版本。
- 搭建按任务验收的评测链路与 Harbor 适配，保留逐题轨迹、同预算工具组对照和失败归因。已验证离线回放与评分链路，并记录小模型未采用增强检索的实验结果。

面向百度突出长任务约束与反馈，快手突出全栈执行与真实工作流，腾讯突出人机审批、恢复与数据边界，阿里 Qoder 突出真实仓库修复和轨迹归因，字节 TRAE 突出 CLI、上下文与 Harness 消融。新增数字直接引用可复现报告，并带上样本数、模型与任务版本。
