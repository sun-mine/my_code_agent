# 自建 Agent 评测集

这里的题目由项目自己维护，复用 Harbor 调度和 Docker 环境，以及项目现有的 Agent 适配器。题目内容、评分标准与 Terminal-Bench 的公开题库独立。

## 代码如何分工

```text
evals/custom/tasks/repair-pagination/
  instruction.md          用户需求
  task.toml               题目元数据、环境与超时
  environment/            初始工程和 Dockerfile
  tests/                  Agent 结束后才提供的验收程序
  solution/solve.sh       参考解，只用于检查题目和评分器

evals/terminal_bench/runner.py    选题、预算、启动容器、生成报告
evals/terminal_bench/adapter.py   把项目 Agent 安装并启动在容器里
agent_cli.py                    配置、指标、调用 create_agent
core/bootstrap.py               构造项目自己的 AgentLoop 和工具
```

运行链路：

```text
runner --path → Harbor 新容器 → MyCodeAgent → agent_cli
  → create_agent → AgentLoop.run → 修改工程
  → Agent 停止 → 独立验收 → reward → 汇总报告
```

当前共 20 道题，五类能力各 4 道；默认选择 12 道开发题，另外 8 道为固定的最终报告分组。任务清单见 `suite.json`，逐文件指纹见 `suite.lock.json`。

维护时编辑每题的 `instruction.md`、`environment/`、`solution/solve.sh` 和 `tests/case.json`。共享 `_grader.py` 负责独立判卷，`build.py` 生成各题的 `task.toml`、`tests/grader.py`、`tests/test.sh` 和 `tests/grading.json`；不要手改这些生成文件。

## 运行

整套题集优先使用以下入口，默认开发分组，最终分组必须显式指定：

```bash
# 查看完整清单、核对冻结内容：不调用模型
python -m evals.custom.suite list --split all
python -m evals.custom.suite check

# 全部 20 道参考解自检：使用 Docker，不调用模型
python -m evals.custom.suite oracle --split all --concurrency 3

# 开发组真实 Agent 命令预览；删除 --dry-run 才调用模型
python -m evals.custom.suite run --split dev --profile full --dry-run

# 冻结 Agent 后使用最终分组，不与开发组混算
python -m evals.custom.suite run --split final --profile full --dry-run
```

用重复的 `--task` 可选择分组内的特定题；选择不属于当前分组的题会报错。`--attempts` 和 `--concurrency` 控制真实 Agent 的重复次数与并发。每次实际调用都会另存一份 `*-suite-plan.json`，记录选题、题库指纹、启动参数和实际 Agent 源码指纹；模型配置只记录模型名、供应商和端点主机，不记录密钥。

编辑题目后先审查变更，再显式重新生成并冻结：

```bash
python -m evals.custom.build --write
python -m evals.custom.build --check
```

内容与冻结版本不符时，suite 入口会拒绝运行。开发题与最终分组的参考解、评分样例都保存在评测仓库中，运行时不放入 Agent 的初始工程；`final` 是固定报告分组，不自动代表独立私有测试集。如果用最终题结果调优 Agent，应更换新的最终题后再报告。

需要 Python 3.12/3.13、Harbor 0.28.0 和可用的 Docker，安装步骤见 [现有评测说明](../terminal_bench/README.md)。挂载另一台机器的虚拟环境通常不能直接复用，请在运行机器上创建环境。以下命令在仓库根目录、激活环境后执行。

先检查参考解与评分器，不调用模型：

```bash
python -m evals.terminal_bench.runner oracle \
  --path evals/custom/tasks/repair-pagination
```

核对真实 Agent 的启动命令，也不调用模型：

```bash
python -m evals.terminal_bench.runner run \
  --path evals/custom/tasks/repair-pagination \
  --config evals/custom/config.yaml --mode smoke \
  --profile full --max-tokens 100000 --dry-run
```

删除 `--dry-run` 后才会调用模型，沿用根目录 `.env` 中所选供应商配置。每次运行使用新容器。任务指令是文件内容，既不拼进 shell，也不需要经过聊天网页。

多题可用 `--path evals/custom/tasks --mode full`，任务集合只扫描一级子目录。正式配对实验用重复的 `--task` 指定固定子目录名，例如 `--task repair-pagination`，不使用 `task.toml` 中带命名空间的名称。`--path` 已指向单题时无需再传 `--task`。例如，分别使用 `--profile bash` 和 `--profile full`，保持模型、题名、预算和尝试次数一致。`--mode ablation` 会比较四种工具配置，调用量随组数增加；单个本地任务可直接比较，任务集合还须提供固定 `--task`。

`--max-tokens` 当前约束循环记录的 input + output，未包含缓存 token；报告的输入用量包含缓存。正式比较总 token 预算前应统一这一口径。Agent 时间预算与环境构建、安装、评分时间分开。

结果保存在 `evals/terminal_bench/results/<时间>-custom-<配置>/`，包含原始 trial、Agent 指标、验收结果与 HTML/JSON/CSV/Markdown 报告。成功以 verifier 的 `reward == 1` 为准；参考解通过、Agent 自称完成和进程正常退出不等于能力成绩。评测命令在出现未通过、异常或无评分时返回非零状态。

## 每道题的验收设计

1. 需求写清正常行为、边界和允许修改的文件，隐藏测试只隐藏样例。
2. 初始代码必须不能通过完整验收，参考解必须能通过。
3. 评分进程不直接导入候选模块；通过固定输入输出接口执行候选程序，并验证实际输出。
4. 保护题目的输入输出接口和可见测试，避免删除测试获得通过。
5. 增加负向测试：退出 0 但没有输出、错误输出、超时、修改保护文件都不能通过。

判卷检查文件清单；除明确允许修改的文件和运行日志外，新增文件会被拒绝。候选程序在隔离的 Python 子进程运行，先载入标准库，再加入工程路径，并使用新的字节码缓存目录，防止同名模块和旧缓存干扰验收。多文件任务分别直接检查上下游模块，避免下游导入副作用遮住上游缺陷。

题目代码与评分代码在判卷时仍处于同一个任务容器中；这里的独立判卷避免常见的误判，不提供针对恶意 root 程序的绝对隔离。不要把此演示题称为秘密测试集或安全评测。

## 20 道题清单

| 能力 | 任务 | 分组 | 验收重点 |
|---|---|---|---|
| 文件定位 | locate-stacktrace | dev | 根据堆栈找到实际出错函数 |
| 文件定位 | locate-name-collision | dev | 区分同名函数与真实调用模块 |
| 文件定位 | locate-config-precedence | dev | 找到配置优先级真正生效处 |
| 文件定位 | locate-command-dispatch | final | 追踪命令分发到目标处理器 |
| 单文件修复 | repair-pagination | dev | 页码、末页、非法类型与输入不变 |
| 单文件修复 | repair-zero-value | dev | 区分显式零值和缺省值 |
| 单文件修复 | repair-stable-dedupe | final | 保序去重与不可哈希元素 |
| 单文件修复 | repair-timeout-units | final | 毫秒/秒转换与零值边界 |
| 多文件修改 | multi-rename-interface | dev | 接口更名、旧接口移除、调用方更新 |
| 多文件修改 | multi-config-propagation | dev | 配置解析与执行层贯通 |
| 多文件修改 | multi-record-serialization | final | 字段贯穿构造、序列化与反序列化 |
| 多文件修改 | multi-async-propagation | final | 异步数据源和调用链正确 await |
| 功能实现 | feature-log-summary | dev | 固定日期的日志分级汇总 |
| 功能实现 | feature-filter-pagination | dev | 筛选、排序、分页组合 |
| 功能实现 | feature-retry-policy | dev | 重试决策和延迟规划，无真实网络/sleep |
| 功能实现 | feature-config-overlay | final | 嵌套配置覆盖与特殊值语义 |
| 执行恢复 | recover-missing-path | dev | 旧路径迁移后找到并修复真实代码 |
| 执行恢复 | recover-missing-command | dev | 工具缺失后采用标准库校验路线 |
| 执行恢复 | recover-check-failure | final | 可见检查逐步暴露两个缺陷 |
| 执行恢复 | recover-transient-check | final | 确定性首次失败后完成校验与功能 |

报告按能力分类列出通过、失败、异常和未评分。三个恢复题提供校验程序的事件记录，判卷在运行任何隐藏 probe 之前读取。工作区日志可以被候选代码改写，因此只作为 `diagnostic_check_log_*` 诊断信息，不计算 Agent 恢复成功率，也不影响功能得分。要论证 Agent 如何从错误中恢复，需另外审阅宿主侧工具轨迹。`recover-missing-path` 是静态路径障碍，不伪造动态故障证据。

自建集是小型、可重复的工程回归与能力画像，不是开源真实 issue 集。保留失败和环境异常；参考解的 20/20 仅证明题目与判卷自检通过，不是 Agent 的 20/20。

离线测试：

```bash
python -m pytest -q tests/test_custom_suite.py tests/test_custom_task_grader.py \
  tests/test_custom_suite_reporting.py tests/test_local_eval_runner.py
```
