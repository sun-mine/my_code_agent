# Code Agent 项目改造总结

本次改造把工具调用、上下文管理和中断恢复接入同一条执行流程。模型每一步能看到的工具，由同一份快照约束实际执行。长日志可以缩成预览，模型仍能按引用回查。进程中断后，系统能区分已确认结果和待核实写入。

**最有代表性的结果**是 24 组压缩回放中，调用与结果配对通过数从 12 组增至 24 组。固定双轮长日志任务的估算总输入下降 40.3%。代价是新会话要写入 SQLite，四个小文件的冷启动读取批次中位耗时增加约 38.8 ms。

本次对比以 Git 提交 `0b7deae45545307e4ee7404f60feac80e3a9fece` 为基线。改造版由[默认配置回放记录](runtime-serial.json)中的 `source_hash` 标识。核对时，工作区运行时代码和回放脚本的指纹均与记录一致。本文总结实际落地的改动，原设计见[实施方案](agent-context-tools-implementation-plan.md)，详细数据见[实验报告](agent-runtime-results.md)。

## 这次做了什么，修了什么

| 新增或重构的能力 | 解决的问题 |
|---|---|
| 统一工具执行器和每轮权限快照 | Plan 模式隐藏写入工具后仍能执行，审批期间函数被替换后仍可能继续调用 |
| 按工具批次压缩，原始历史与模型请求分开 | 后台通知插入后调用与结果错配，裁剪直接改写历史并截掉关键报错 |
| 完整请求预算与长输出回查 | 只计算历史会漏算工具定义和通知，大段日志反复占用窗口 |
| SQLite 会话日志与写入确认 | 中断后无法判断上次写入是否完成，重试可能重复修改文件 |
| 按工作区绑定文件和记忆工具，限制子任务权限 | 多工作区切换时可能读错文件或记忆，只读探索任务能调用通用命令 |
| 离线回放、集成测试和可选读取并发 | 能独立核对文件是否改变、证据是否保留，并区分慢读取收益与小文件开销 |

## 1. 用一次排障看改造前后的区别

假设用户要求“只分析测试失败原因，先不要改代码”，并在 Web 端进入 Plan 模式。Agent 读取测试日志和源文件，期间收到一条后台通知。

| 环节 | 旧版暴露的问题 | 这次的处理 |
|---|---|---|
| 工具选择 | Plan 隐藏了写入工具，但执行时仍可能从完整函数表找到它 | 模型请求与执行器共用本步工具快照。快照中没有的写入请求在进入函数前被拒绝 |
| 诊断保留 | 裁剪长标准输出时，后面的标准错误可能一同丢失 | 分别为标准输出、标准错误生成预览，保留退出码。支持原件回查的入口会尝试保存长输出 |
| 插入通知 | 固定截取末尾 6 条消息可能切开调用和结果 | 根据调用 ID 检查未返回的结果，只在整批结束后切分历史 |
| 重启续做 | 快照可能落后于实际工具执行，难以判断写入是否完成 | 从快照序号继续重放。若写入结果待核实，拦截同一会话中相同工具、相同参数的重试 |

第一次复现时，只在第 5 次工具结果后多插入一条通知，旧版保留段的开头就从“第 5 次调用”变成了“第 5 次结果”。这解释了为什么需要按调用关系选择压缩边界。原始案例见[联合复现记录](agent-context-and-tools.md#3-只多一条后台通知会怎样)。

## 2. 代码具体改了什么

### 阶段一　建立可重复的对照

新增 [runtime_replay.py](../evals/runtime_replay.py) 和 [runtime_compare.py](../evals/runtime_compare.py)。同一驱动可以指向旧版或新版目录，使用固定模型响应和临时工作区，记录工具清单、权限检查、历史完整性、请求大小与耗时。分阶段实验在发送时保存请求副本，避免后续裁剪改变前一轮的计量结果。

新旧版都注册了 **53 项本地工具定义**。这个数字不等于每个入口都向模型发送 53 项。临时 Git 仓库中，Web 初始声明由 11 项变为 13 项。交互式 CLI 移除了没有执行绑定的 `load_tools`，补充 `task` 和 `read_artifact`，声明数由 53 项变为 54 项。评测 CLI 的 `bash` 和 `files` 仍分别只有 1 项和 7 项。

### 阶段二　统一工具执行和审批

新增 [ToolStep 与 ToolExecutor](../core/tool_runtime.py)，由[主循环](../core/loop.py)、[子智能体](../core/subagent.py)和[团队管理器](../components/team_manager.py)复用。GitHub 链接预取和自动验收也经过执行器。

1. 每次模型请求前，固定工具定义与处理函数。动态加载的工具下一步才可调用。
2. 检查调用 ID、调用额度、JSON Schema 和角色允许范围。拒绝模型传入以下划线开头的内部参数。原生工具调用优先，XML 兼容解析默认关闭。
3. 需要审批的写入在用户批准后重新核对参数、函数绑定与取消状态。等待期间发生的同名函数替换会使调用失效。
4. 分开记录提议、决策、执行和最终结果。读取一份内容为“测试失败”的日志，读取动作本身仍可成功。
5. Explore 子智能体只能使用父级允许的只读工具，不能直接执行通用 Shell。子任务使用独立消息历史，与父任务共用调用和 Token 额度。团队任务受父运行生命周期约束。

### 阶段三　保留工具证据，支持中断恢复

新增 [RuntimeStore](../components/runtime_store.py)，按工作区和会话隔离 `.agent/runtime/` 下的 SQLite 日志与输出文件。Web 保留既有 JSON 快照和界面事件序号，[会话加载器](../components/session_store.py)按快照记录的日志位置恢复后续消息。

- **写入前**先持久化操作意图。记录失败时不进入写入函数。
- **写入后**在同一事务提交工具结果和确认状态。恢复时只读已记录结果。
- **中途崩溃**可能发生在外部写入完成、确认记录尚未提交之间。此时结果标为未知。交互式 CLI 可用 `--resume SESSION_ID` 恢复，`/pending` 查看待核实操作，人工确认实际状态后用 `/confirm ID` 解除限制。该保护不保证外部服务恰好执行一次。
- **长输出**在支持 `read_artifact` 的入口超过 4,096 字符时尝试脱敏保存。[命令执行器](../components/command_runner.py)保留首次截断前的输出。回查验证会话归属、有效期和文件摘要，支持行范围及字符偏移。单件上限 8 MiB，有效期 7 天。超限或保存失败返回状态，不生成虚假引用。

### 阶段四　从原始历史构建模型请求

新增 [ContextBuilder](../core/context_runtime.py)，重写[裁剪和压缩逻辑](../components/compactor.py)。原始消息用于恢复和审计，模型每次接收针对本步构建的副本。

```text
原始消息与已保存的摘要视图
  → 加入后台通知、收件箱和本步工具定义
  → 合并重复读取的展示内容，缩短旧结果
  → 估算完整请求，检查窗口、输出预留和运行剩余额度
  → 空间不足时移除可选记忆，进一步缩短预览
  → 仍超限时尝试按完整工具批次摘要，再次计量
  → 有可用输出额度才发送请求
```

- **配对保护**由 `safe_cut` 跟踪未闭合的调用 ID。摘要候选必须更短且配对完整才会应用。保留用户原话，附带有限数量的文件、命令、错误和原件引用。
- **记忆检索**沿用[已有记忆管理器](../components/memory_manager.py)，新增显式引用 `@memory(分类,键)`，附带来源和内容版本。当前每次最多处理前三个引用匹配，单项最多注入 800 字符。这里没有引入新的向量检索或自动记忆重排。
- **重复读取**只缩短模型视图中相同参数、相同内容的成功读取结果。工具本身仍会执行，文件发生变化后可读到新内容。
- **预算统计**区分单次模型窗口和本次任务累计额度。估算包含系统提示、消息与工具定义，摘要和子任务返回的实际 usage 另行计入。状态页复用最近一次上下文计划，见[管理接口](../api/routes/admin.py)。

### 阶段五　增加可选并发和执行追踪

连续的白名单读取可以并发，结果按原始调用顺序交回模型。写操作隔开前后两组读取。例如“读 A、读 B、写 A、再读 A”的最后一次读取必须看到新内容。对照显示小文件没有稳定收益，默认保留串行。

[评测记录器](../evals/terminal_bench/metrics.py)和[分析程序](../evals/terminal_bench/analyze.py)增加了提议数、实际执行数、拒绝数、参数错误、重复读取、原件卸载与回查、工具定义和请求估算等指标。可据此区分模型没有选工具、执行器拒绝调用、工具执行失败三类问题。

## 3. 具体参考了什么

下面按仓库已有调研和实施方案追溯设计来源。前四项直接对应本次设计，后面列出相关调研与评测思路。项目指标全部来自本地实验。

| 参考资料 | 借鉴的机制 | 项目中的对应实现 |
|---|---|---|
| DeepSeek Harness [Tools](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/tools) | 每步固定工具，撤销后失效 | `ToolStep` 捕获定义和函数，执行前复核绑定 |
| DeepSeek Harness [Session](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/session)、[Compaction](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/compaction)、[Persistence](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/persistence) | 分开原始历史与可见上下文，明确持久化边界 | SQLite 事件、增量检查点、独立摘要视图。SQLite 和操作确认事务是本项目的实现选择 |
| [Kimi Code 压缩保留逻辑](https://github.com/MoonshotAI/kimi-code/blob/9b71280195198400630aa4c4a7b6a48c4bb4ac42/packages/agent-core-v2/src/agent/contextMemory/compactionRetention.ts#L383) | 调用与返回成组保留，保护用户输入 | `safe_cut` 选择完整批次边界，通知插入和连续压缩纳入测试 |
| MiniMax Code [工具输出存储](https://github.com/MiniMax-AI/minimax-code/blob/83d6ef829e74471eef2ab0adfac9fad361c71967/packages/harness/src/compaction/execution/tool-output-artifact-format.ts)、[压缩触发](https://github.com/MiniMax-AI/minimax-code/blob/83d6ef829e74471eef2ab0adfac9fad361c71967/docs/tui-capabilities.md#automatic-context-compaction-trigger) | 大结果转为引用，计算窗口时预留输出 | 预览、按行回查、单次窗口余量 |
| [Codex App Server](https://openai.com/index/unlocking-the-codex-harness/) 与 Claude Code [Hooks](https://code.claude.com/docs/en/hooks)、[子智能体](https://code.claude.com/docs/en/sub-agents) | 运行事件、审批时机与角色权限的设计对照 | 用运行、步骤和调用 ID 关联事件，子任务只获得授权子集。未实现完整的外部插件协议 |
| [The Complexity Trap](https://arxiv.org/abs/2508.21433) | 将低成本裁剪与模型摘要分开比较 | 同时统计主请求和摘要请求，检查提前压缩是否值得 |

本地调研入口包括[工具与上下文联合分析](agent-context-and-tools.md)、[上下文管理调研](agent-context-management-research.md)、[工具调用调研](agent-tool-calling-research.md)和[评测手册](agent-runtime-evaluation-playbook.md)。

## 4. 实测改善与代价

| 检查项 | 旧版 | 新版默认 | 结论 |
|---|---:|---:|---|
| 压缩后调用和结果配对 | 12/24 | 24/24 | 提升 50 个百分点 |
| 原始历史未被改写 | 0/24 | 24/24 | 所有回放均通过深拷贝对比 |
| 首次错误标记在压缩后仍可见 | 0/24 | 24/24 | 最终视图保留指定诊断 |
| Plan 模式实际改动的临时文件 | 4/4 | 0/4 | 4 次合法读取仍全部执行 |
| 大输出后的下一次请求估算输入 | 13,288 | 2,826 | 降低 78.73% |
| 固定双轮长日志任务估算总输入 | 20,891 | 12,469 | 降低 40.31% |
| 4 个真实小文件的新会话批次中位耗时 | 0.881 ms | 39.682 ms | 增加 38.801 ms，包含新建日志与事务提交 |

**为什么没有把摘要阈值调得更低？** 同一双轮任务中，默认配置的两次请求合计 12,469。把阈值降到 4,000 后，两轮请求缩短为 3,797 和 3,308，但额外摘要消耗 7,270，合计 14,375，比默认配置多 15.29%。这次回放中，大输出卸载已经足够。

**为什么没有默认开启四路并发？** 在同版、开启持久化的条件下，4 个各等待 10 ms 的模拟读取由串行 92.085 ms 降至四路 54.091 ms。真实小文件却从 39.682 ms 增至 42.491 ms。两组均预热一次，再计时 31 次。41.26% 的降幅只适用于这组模拟慢读取的同版对照。

**实验边界。** 24 组来自 6 种调用数量与 4 种通知数量的组合。回放固定模型响应，Token 按 UTF-8 JSON 字节数除以 4 向上取整。本次结果不能推出在线模型的任务成功率、计费金额或端到端速度改善。上次完整验收在 WSL Ubuntu 通过原有 370 项和新增 28 项，共 398 项。Windows 验证了新增 28 项。本次整理重新核对了数据和代码指纹，未重跑完整测试。

## 5. 如何核对和使用

从仓库根目录执行以下命令。第一条检查已保存的原始记录并重算差异，第二条运行新增测试。

```bash
python evals/runtime_compare.py
python -m pytest -q tests/test_runtime_integration.py
```

[旧版原始记录](runtime-before.json) · [新版默认串行](runtime-serial.json) · [新版四路并发](runtime-after.json) · [集成测试](../tests/test_runtime_integration.py) · [三组实验复现步骤](agent-runtime-results.md#复现)

| 配置 | 默认值 | 用途 |
|---|---:|---|
| `AGENT_CONTEXT_WINDOW` | 128000 | 单次模型窗口，按实际模型配置 |
| `AGENT_MAX_TOKENS` | 100000 | 一次运行的累计额度 |
| `TOKEN_THRESHOLD` | 100000 | 触发上下文缩减的估算阈值 |
| `AGENT_AUTO_COMPACTION` | 1 | 设为 0 可关闭自动模型摘要，仍保留预览和预算检查 |
| `AGENT_READ_WORKERS` | 1 | 设为 4 可验证慢读取并发效果 |
| `AGENT_XML_TOOLS` | 0 | 仅在需要兼容纯 XML 工具回复时启用 |

后续优先补两项验证。第一，在[自建 20 项任务集](../evals/custom/suite.json)上固定模型、仓库和预算，用独立验收程序比较任务完成率、回归题目、实际用量和耗时。第二，分别测新建会话与复用会话，拆分数据库初始化、事务提交和工具执行耗时，再评估优化写入开销的方案。
