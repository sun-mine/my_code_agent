# 记忆系统的数据流

[返回面试指南](../Code-Agent架构与面试指南.md) · [查看 PNG 架构图](agent-memory.png)

图中展示项目知识与会话消息进入模型请求的路径。两张长期记忆表由 `MemoryManager` 读写。编辑此文件不会自动更新指南中的 PNG。

```mermaid
graph TD
    Save["memory_store 写入项目事实"] --> Facts["longterm.db · facts 同键更新"]
    Learn["memory_experience 记录情境和结果"] --> Exp["longterm.db · experiences 追加经验"]
    Facts --> Ref["MemoryProvider 显式引用"]
    Facts --> Lookup["memory_recall 或 memory_search"]
    Exp --> Search["memory_query_experience 按情境关键词查询"]
    Ref --> Candidate["候选事实 · 预算紧张时移除"]
    Lookup --> History["会话消息历史"]
    Search --> History
    Journal["RuntimeStore · events.sqlite"] --> Restore["从检查点恢复原会话"]
    Restore --> History
    Candidate --> Builder["ContextBuilder 构建请求视图"]
    History --> Builder
    Builder --> Model["本轮模型输入"]
```
