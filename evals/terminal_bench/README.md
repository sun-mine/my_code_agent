# 用 Terminal-Bench 评测 my_code_agent

在仓库根目录用 Python 3.12 或 3.13 和 Docker Compose v2 以上运行。首次配置执行前两行，之后只需激活环境。

```bash
python3 -m venv .venv-bench
.venv-bench/bin/python -m pip install -r evals/terminal_bench/requirements.txt
source .venv-bench/bin/activate
python -m evals.terminal_bench.runner doctor
python -m evals.terminal_bench.runner oracle
python -m evals.terminal_bench.runner run --mode smoke --dry-run
python -m evals.terminal_bench.runner run --mode smoke
```

- doctor 检查 Harbor、当前供应商的配置字段、Docker Compose 和 Docker 服务。它不请求模型，也不保证远端可达。Docker 出现 permission denied 时，在有 Docker Desktop 访问权限的终端运行 `docker info`，确认 Server 信息正常。不要公开 Docker Socket。
- oracle 使用 Harbor 的 hello-world 参考解，检查下载、容器和评分，不调用模型。它不能验证自定义 Agent 的安装和推理。
- smoke 在 Terminal-Bench 4.1（Hub revision 5）中最多跑一题。默认一次尝试，调用模型可能扣费。用 `--task 任务名` 选择特定题，多个任务重复传入该选项。每道题都复用官方镜像与工作目录，Agent 限制和 Harbor 官方超时中先到者生效。
- 不要直接在宿主机用 CLI 执行外部题目。CLI 具有本地命令执行能力，只有 Harbor 的 Docker 路径提供任务隔离。

对 `vf2-speedup-networkx` 可加 `--diagnostic-checks`，让 Agent 在优化前先检查包导入、基础图操作和同构接口。这个开关会追加任务提示，诊断成绩应单独记录。

用 `--max-tokens` 覆盖本次运行的 token 预算。

## 模型与隔离

沿用根目录 .env 里的 LLM_PROVIDER 及该供应商的 *_MODEL、*_BASE_URL、*_API_KEY 和 *_AUTH_MODE。--model 只替换模型标识，接口须兼容 Anthropic Messages 流式工具调用。容器内的 localhost 指向容器自身。Mac 上使用本机 Ollama 可在宿主机设置 `export TB_CONTAINER_BASE_URL=http://host.docker.internal:11434`，同时确认服务和任务网络策略允许访问。

容器安装目录是 /installed-agent/my-code-agent。仅上传 core、components、tools 下的顶层 Python 文件和入口、指标模块，不上传 .env、.git 或已有会话。优先使用独立 venv，缺少 Python 3.10+ 或 venv 时尝试 curl 和 uv。安装阶段需要下载依赖，受限网络或特殊基础镜像可能导致 setup 失败。每次尝试使用新容器，Agent 的 .agent 和 .errors 存在该任务工作目录内。

只在启动 CLI 时注入所选模型配置。CLI 构建配置后清理子进程继承的密钥。容器内有权限的程序仍可能读取进程信息，请使用评测专用限额密钥。不要上传含敏感信息的日志。工具参数、截断的输出和异常可能包含任务数据。默认不记录思考流。结果目录已加入 .gitignore。

## 对照实验

```bash
python -m evals.terminal_bench.runner run --mode small --concurrency 2
python -m evals.terminal_bench.runner run --mode smoke --task vf2-speedup-networkx --attempts 3
python -m evals.terminal_bench.runner run --mode ablation --task vf2-speedup-networkx --dry-run
python -m evals.terminal_bench.runner run --mode full --dry-run
python -m evals.terminal_bench.runner report
```

small 上限 10 题，full 默认全部。删除 --dry-run 才会开始实际执行。--mode 控制规模，--profile 控制工具。ablation 依次执行 bash、files、full、subagent 四组，明确传入相同题名以便配对，每组单独生成报告。bash 只开放命令，files 增加读写、编辑与目录搜索，full 再开放符号检索、压缩工具、任务、记忆、安全和后台工具，subagent 额外开放 task。自动上下文压缩在全部组中沿用原循环。团队、交互询问、外部审查及动态加载工具不在评测白名单。多组实验会成倍增加调用量。

用 --config 提供另一份 config.yaml，--limit、--attempts、--concurrency 可直接覆盖。切换题库时先核对 verifier 的 reward 字段和评分范围。正式对比时固定任务版本、题名、模型、预算和代码提交。

## 结果

每个作业在 evals/terminal_bench/results 下保留 Harbor 原始配置与结果、每次尝试的 agent/metrics.json 和 metrics.jsonl，以及 report.html、report.md、report.json、report.csv。report 命令默认读取最新作业，也可传入作业目录。Harbor 的 verifier_result.rewards.reward 决定二元通过结果，进程正常退出、预算用完或 Agent 自称完成都不代表通过。Oracle 用于排查环境，不能计入模型成绩。

本地报告按已有 trial 统计，尚未生成结果文件的尝试不计入。异常与无评分单列，有缺失评分或任一题尝试数不足时对应 Pass@k 显示 N/A。统计先按题算 1-C(n-c,k)/C(n,k)，再跨题平均。Token 覆盖返回用量的主循环、压缩和子智能体请求，工具次数和轮数按主循环事件记录。耗时是 CLI 执行时间。无费用数据时不估算价格。自定义事件日志用于排障，未转换为 ATIF 排行榜提交格式。

离线测试可运行 `python -m pip install pytest` 和 `python -m pytest -q tests/test_terminal_bench.py`，模型响应和 Docker 环境均模拟。

## 有预算上限的首次试跑

`config.resume-smoke.yaml` 单独固定 Terminal-Bench 2.1 的 Hub revision 6，适合先检查读取文件、调用命令、写入结果和官方评分是否连通。它与上面的 4.1 配置、既有 `vf2-speedup-networkx` 记录分别统计。

```bash
python -m evals.terminal_bench.runner run \
  --config evals/terminal_bench/config.resume-smoke.yaml \
  --mode smoke --task log-summary-date-ranges --profile full \
  --attempts 1 --concurrency 1 --max-tokens 100000
```

这次只尝试一道日志统计题：30 轮、60 次工具调用、Agent 时间预算 300 秒。`--max-tokens 100000` 当前只约束循环累计的 `usage.input_tokens + usage.output_tokens`；指标记录还会加上缓存 token，因此报告总量可能超过 10 万。这不是供应商账单的硬限额，正式做等 token 预算对照前须统一两处口径。环境构建和评分另计耗时。首次可在命令末尾加 `--dry-run` 核对参数。

单题通过只证明该任务完成，不能写成整套 Terminal-Bench 通过率。后续应在看到结果前冻结题单，对 `bash` 与 `full` 使用相同模型、任务、预算和尝试次数，保留失败及环境异常，分别报告完成率、实际耗时、token 和工具调用数。重复运行同一道开发题的结果不能当作未见任务的泛化证据。

## 使用自己的题目

`run --path 本地题目目录` 复用同一 Agent 适配器，`oracle --path 本地题目目录` 检查该题参考解。完整的分页修复示例、目录职责和运行命令见 [自建评测集](../custom/README.md)。本地任务结果的作业名带 `custom`，与公开基准分别记录。
