# Code Agent 请求与执行流程

[返回面试指南](../Code-Agent架构与面试指南.md) · [查看 PNG 架构图](agent-architecture.png)

下图展开了验证和计划分支。使用 Typora 时，请在偏好设置的 Markdown 选项中启用图表。编辑此文件不会自动更新指南中的 PNG。

```mermaid
graph TD
    Web["React 工作台 · Flask / Socket.IO"] --> Loop["AgentLoop.run 主循环"]
    CLI["Python CLI"] --> Loop
    Mem["MemoryManager 项目事实"] -->|显式引用| Builder["ContextBuilder 构建本轮请求"]
    Log["RuntimeStore 日志和检查点"] -->|历史和压缩视图| Builder
    Loop --> Builder
    Builder --> Model["模型流式响应"]
    Model -->|提出工具调用| Exec["ToolStep + ToolExecutor"]
    Exec -->|提交计划| Validate["校验任务图和权限"]
    Validate -->|允许执行后| Plan["Orchestrator 调度与验收"]
    Plan -->|受控读写和验证| Exec
    Model -->|直接路径结束本轮| Check{"需要执行配置的验证命令吗"}
    Check -->|需要| Exec
    Check -->|无需验证| Done["结束或标记未完成"]
    Exec -->|工具结果和执行记录| Log
    Exec -->|工具结果或失败反馈| Loop
    Exec -->|计划节点的执行结果| Plan
    Exec -->|直接验证通过或达到修复上限| Done
    Exec -->|记忆工具| Mem
    Plan -->|完成或暂停| Done
```
