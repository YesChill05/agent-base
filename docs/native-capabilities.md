# AgentScope 2.0.13 原生能力

在项目根目录执行 `PYTHONPATH=src:. .venv/bin/python -m unittest tests.test_native tests.test_plugins`。下表的“对话”和“插件”分别对应这两个测试模块。其余行用 `from agentscope.<模块> import <入口>` 检查公开导出。依赖列说明进一步使用所需条件。仅导入不代表外部服务可用。

|能力|模块与入口|依赖|验证方式与结果|
|---|---|---|---|
|Agent|agent.Agent|模型|对话，原生与工厂两轮一致|
|模型|model.ChatModelBase|测试子类|对话，离线流式调用|
|消息|message.Msg, TextBlock|无额外依赖|对话，读取最终文本|
|格式化|formatter.OpenAIChatFormatter|消息|对话，实例化，未请求供应商|
|工具|tool.Toolkit, FunctionTool|函数|对话，比较工具 schema|
|权限|permission.PermissionEngine|权限规则|导入通过|
|状态|state.AgentState|Agent|对话，下一轮读到历史|
|事件|event.TextBlockDeltaEvent|流式模型|对话，逐段断言|
|上下文|agent.ContextConfig, state.ReplyContext|模型上下文|导入通过|
|中间件|middleware.MiddlewareBase|Agent|插件，审计日志|
|MCP|mcp.MCPClient|MCP 服务|导入通过|
|Skill|skill.LocalSkillLoader|本地技能目录|导入通过|
|RAG|rag.KnowledgeBase, QdrantStore, middleware.RAGMiddleware|向量模型与 Qdrant 客户端和服务|本地内存模式静态及工具检索通过，外部服务未验证|
|Embedding|embedding.EmbeddingModelBase|向量模型|确定性向量测试通过，真实模型未验证|
|工作空间|workspace.LocalWorkspace|可访问目录|导入通过|
|流水线|pipeline.TeamPipeline|团队成员|导入通过|
|SOP|sop.SOPEngine|SOP 定义|导入通过|
|凭据|credential.OpenAICredential|密钥|对话，使用离线占位值|
|分类|classifier.ClassifierModelBase|分类模型|导入通过|
|语音|asr.ASRModelBase, tts.TTSModelBase|音频与语音服务|导入通过|
|实时交互|realtime.RealtimeModelBase, agent.RealtimeAgent|实时模型|导入通过|
|应用|app.create_app|应用依赖|核对发布包导出，初次导入缺 apscheduler|
|终端|console.ConsoleRenderer, launch_console|终端|导入通过|
|终端 UI|tui|agentscope[tui]|缺少可选依赖，未运行|
|异常与类型|exception.AgentOrientedException, types.ErrorInfo|无额外依赖|导入通过|
