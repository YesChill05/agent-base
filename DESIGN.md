# agent基座设计规范

本规范适用于原生 Agent 装配、对话服务、存储和 Web 界面。产品显示名为 **agent基座**，Python 包与 CLI 沿用 `agentbase`。首版面向本机单用户，主要路径是选择或新建会话、发送消息、阅读流式回复、停止或重试，再从历史继续。

## 1. 系统边界

```mermaid
flowchart LR
  Browser[浏览器] --> Next[Next.js 同源代理]
  Next --> API[FastAPI]
  API --> PG[(PostgreSQL)]
  API --> Factory[Python 装配入口]
  CLI --> Factory
  SDK --> Factory
  YAML[服务端配置] --> Factory
  Factory --> Plugins[受信插件]
  Factory --> Agent[原生 Agent]
  Plugins --> Agent
  Agent -. 可选 .-> RAG[RAGMiddleware]
  RAG --> Q[(QdrantStore)]
```

| 层 | 职责 | 必须保持的约束 |
|---|---|---|
| SDK 与 CLI | 创建模型、组装 Agent、传入原生消息 | 工厂返回原生 Agent。无插件时原样透传官方构造参数 |
| 插件 | 提供工具和中间件 | 可独立使用，仅依赖公开 API、自己的配置和声明的依赖 |
| FastAPI | 绑定配置版本、协调请求、转换事件 | 只发送公开文本与终态。模型推理、工具执行和状态更新由 AgentScope 管理 |
| PostgreSQL | 持久化会话、消息、原生状态 | 会话内顺序唯一，展示历史和可恢复状态分开存储 |
| Web | 管理输入、选择会话、显示增量与历史 | 只访问同源 /api。组件不读取凭据、不直接连接模型或数据库 |
| 检索 | 按需接入原生知识库 | 未启用时无 Qdrant 连接。集合使用与入库相同的模型和维度 |

本地服务仅监听回环地址。中断句柄保存在单进程内，使用一个 Uvicorn worker。多人使用前需单独设计身份、会话归属、检索权限和跨进程中断。

## 2. 装配与扩展

- `configs/agent.yaml` 是服务端配置。模型字段为 `provider`、`name`，以及可选的 `api_key_env`、`base_url`、`host`、`client_kwargs`。`api_key_env` 只填写环境变量名，省略时按下表取该供应商的默认变量，显式设置优先，变量缺失或为空时配置失败。`provider` 区分大小写，只支持下表 12 项，其他值配置失败。`base_url` 仅下表标注的供应商可用，必须以 `http://` 或 `https://` 开头并原样透传，不自动补全或改写。省略时 `openai`、`openai_responses`、`anthropic` 使用官方客户端默认地址，其余使用凭证默认地址。`host` 仅 `ollama` 可用，原样传给 `OllamaCredential`，省略时由 Ollama 客户端取默认地址，`ollama` 不读取任何密钥。对不适用的供应商设置 `base_url` 或 `host` 会在装配时配置失败，错误信息指明字段名，不回显字段值与密钥。`client_kwargs` 是可选映射（键为非空字符串，省略时为 `None`，非映射值含显式 `null` 在加载时配置失败），对全部 12 个供应商统一以 `client_kwargs=` 原样透传给官方模型构造器，不解析、不改写、不合并默认值，可用键以各 SDK 构造参数为准。顶层键 `api_key`、`base_url`、`host`、`organization` 为保留键，出现时（含空值）装配失败，错误信息只含 `client_kwargs` 与键名；SDK 拒绝参数时报“模型客户端初始化失败，请检查 model 配置”，均不回显参数值、凭据或底层异常。不得在 `client_kwargs` 中放密钥，包括请求头，保留键检查不识别嵌套内容。

  | provider | 默认变量 | 可选字段 | 省略 `base_url` 时的地址 |
  |---|---|---|---|
  | `openai` | `OPENAI_API_KEY` | `base_url` | 客户端默认 |
  | `openai_responses` | `OPENAI_API_KEY` | `base_url` | 客户端默认 |
  | `deepseek` | `DEEPSEEK_API_KEY` | `base_url` | `https://api.deepseek.com` |
  | `anthropic` | `ANTHROPIC_API_KEY` | `base_url` | 客户端默认 |
  | `gemini` | `GEMINI_API_KEY` | 无 | 不适用 |
  | `dashscope` | `DASHSCOPE_API_KEY` | `base_url` | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
  | `moonshot` | `MOONSHOT_API_KEY` | `base_url` | `https://api.moonshot.cn/v1` |
  | `minimax` | `MINIMAX_API_KEY` | `base_url` | `https://api.minimax.io/anthropic` |
  | `zhipu` | `ZHIPU_API_KEY` | `base_url` | `https://open.bigmodel.cn/api/paas/v4` |
  | `volcengine` | `VOLCENGINE_API_KEY` | `base_url` | `https://ark.cn-beijing.volces.com/api/v3` |
  | `xai` | `XAI_API_KEY` | 无 | 不适用，凭证主机为 `api.x.ai` |
  | `ollama` | 不需要 | `host` | 不适用，`host` 省略时为 `None` |

  `gemini`、`ollama`、`xai` 依赖 AgentScope 的 `model-gemini`、`model-ollama`、`model-xai` 可选扩展，已在 `pyproject.toml` 随 `agentscope==2.0.13` 一并声明。升级后原 `deepseek` 配置省略 `api_key_env` 时读取 `DEEPSEEK_API_KEY`，不再读取 `OPENAI_API_KEY`，升级前需确认服务端变量或显式指定。新增 `host`、`client_kwargs` 字段会使配置版本摘要变化（省略 `client_kwargs` 也会序列化为 `null`），旧会话历史仍可读，继续发送需新建会话。默认配置已切到 OpenCode Go 的 `deepseek-v4.1-flash`，密钥变量由 `OPENAI_API_KEY` 改为 `OPENCODE_GO_API_KEY`，升级前需在服务端设置新变量。回滚时还原旧 YAML（并备妥其引用的密钥变量）后回退代码并重启，旧摘要的会话不会被改写。
- 同步入口为 `create_agent`。事件循环内需要注册插件时使用 `await create_agent_async(...)`。调用方提供的模型、状态、工具与中间件应保留。
- 配置使用安全 YAML 解析。只加载受信目录 `plugins/<name>/plugin.py` 中启用的插件。禁用项跳过导入。设置模型拒绝未知字段，错误信息指明插件和字段，隐藏输入值。
- 完成名称、配置和工具冲突检查后再注册。中间件按原有顺序在前、YAML 顺序在后排列。隔离各 Agent 的可变工具注册表。时区和日志路径等配置不可出现在模型可传参数中。
- 审计日志仅记录结果和耗时。消息、快照和工具结果可能包含敏感内容，限制数据库访问，禁止把原生快照、推理过程或凭据写入浏览器响应。
- RAG 使用官方 KnowledgeBase、RAGMiddleware 与 QdrantStore。静态模式验证首轮模型输入，工具模式验证 search_knowledge 返回命中。接入示例见 [native_rag.py](examples/native_rag.py)。CLI 与网页可通过 `rag` 配置启用原生 RAG，并用最小入库命令 `agentbase ingest` 追加文档；未配置 `rag` 时不导入检索依赖、不连接向量服务，仍不做知识库管理平台与运行时热插拔。`rag` 配置的字段、向量供应商（仅 `openai`、`ollama`）与入库规则见 [README](README.md) 的检索章节。`rag` 段进入配置版本摘要，省略时序列化结果与旧版一致。网页按次开关默认关，API 显式 `use_rag` 覆盖配置默认，未传沿用配置；CLI 不带该参数，行为不变。开关不进入配置版本、会话快照与数据库。

## 3. 会话和数据库

以 [初始化 SQL](db/001_init.sql) 为结构依据。配置版本由验证后的配置 JSON 计算 SHA-256。更改配置后历史仍可读，继续发送时遇到版本冲突应提示新建会话。

| 数据 | 生成与使用规则 |
|---|---|
| sessions.id | UUID，同时用于初始原生状态的 session_id |
| sessions.snapshot | JSONB，使用 AgentState.model_dump_json 与 model_validate 往返。仅成功回复更新 |
| sessions.updated_at | 结束一轮时更新。列表按活动时间降序，再按 ID 排序 |
| messages.seq | 从 1 开始，每轮用户和助手各占一个序号。首条用户内容前 48 个字符作为标题 |
| messages.request_id | 一轮共享一个 UUID，唯一约束为会话、请求和角色的组合。独立会话可复用请求 ID |
| messages.status | 用户记录为 done。助手从 pending 转为 done、interrupted 或 error |

### 一轮请求的事务边界

1. 用会话 ID 获取 PostgreSQL 会话级咨询锁。持锁连接贯穿本轮生成，不同会话可独立执行。
2. 在短事务中检查会话、版本和重复请求，恢复上次成功快照，处理遗留 pending，分配序号并写入用户记录与助手占位记录。提交后开始调用模型。
3. 调用原生 reply_stream，逐段发送文本。在模型生成期间保持连接锁，不保持写事务。
4. 在第二个事务中写入助手内容、状态和活动时间。成功时同时写入新快照。事务提交后才允许发送 done。
5. 释放连接与锁。停止或异常产生的部分内容可在历史中显示，下一轮从最近一次成功快照继续。存储本身不可用时，未提交的部分文本可能丢失。

读取历史时尝试获取相同键的事务级锁。只有获得锁才能将遗留 pending 标为 interrupted，避免误改仍在生成的回复。数据库连接池改造必须保留持锁连接的生命周期，并在归还连接前明确释放会话锁。

## 4. Web 接口与流协议

| 方法与路径 | 输入或返回 |
|---|---|
| GET /api/agent | 当前助手名称 name 与严格布尔 rag（`config.rag` 是否存在，即服务端是否具备检索能力） |
| POST /api/sessions | 新会话 id |
| GET /api/sessions | id、title、updated_at 组成的摘要数组 |
| GET /api/sessions/{sid}/messages | 按 seq 升序的展示消息。包含 id、request_id、role、content 和 status |
| POST /api/sessions/{sid}/reply | JSON 请求体包含 UUID request_id、去除首尾空白后 1 至 64000 个字符的 text，以及可选严格布尔 use_rag（非布尔返回 422）。省略或 null 沿用配置（已配置 `rag` 即启用，未配置则关闭）；false 本轮不启用检索，即使已配置 `rag` 也不装配检索、不调用向量模型、不连接向量服务；true 本轮启用检索，若未配置 `rag` 则在建流前返回 HTTP 400 `{"detail": "未配置 RAG"}`，不写数据库、不进入 NDJSON 流。true 且已配置但缺环境变量或依赖时仍以流内 error 事件表达。同一会话不同轮次的开关可以不同 |
| POST /api/sessions/{sid}/interrupt | 建议带查询参数 request_id，防止停止后续请求。返回 interrupted 布尔值 |

回复使用 `application/x-ndjson`。每行一个 UTF-8 JSON 对象，允许零个或多个 delta，随后恰好一个终态。以下为同一轮成功响应。

```jsonl
{"type":"delta","text":"你好"}
{"type":"delta","text":"，有什么可以帮你？"}
{"type":"done","messageId":"c0612615-2877-4aeb-84e8-868c453a6e93"}
```

其他终态为 `{"type":"interrupted"}` 或 `{"type":"error","message":"会话读写失败，请刷新后重试"}`。流开始前的数据库访问失败可返回 HTTP 503。流开始后使用事件表达错误。缺失终态、重复终态和终态后追加内容均按协议错误处理。

前端按会话 ID 和请求 ID 定位助手消息，使用流式解码器保留跨包中文与未完成行。只追加 delta，done 仅确认消息 ID。重试分配新请求 ID。网络结果不确定时先查历史，避免重复执行已提交的工具操作。

## 5. 界面与交互

视觉目标是让用户先看清当前会话、回复内容和可用操作。样式以 [globals.css](web/src/app/globals.css) 为准。

| 项目 | 规范 |
|---|---|
| 色彩 | 正文 #202d31，次要文字 #697779，主操作 #116b61，分隔线 #e4e9e7。状态同时显示文字 |
| 字体与图标 | 系统字体、苹方及无衬线回退，正文 15px，辅助文字 13px，常规 Lucide 图标 18px |
| 桌面 | 左栏 276px，顶栏高 66px。对话和输入区同轴居中，宽度取 760px 与容器 92% 中较小值 |
| 手机 | 宽度不超过 760px 时收起历史栏。抽屉保留搜索、新建、选择和关闭操作。输入区适配底部安全区 |
| 消息 | 用户气泡靠右，助手内容左对齐。代码块内部横向滚动，长文本换行，历史与实时内容共用渲染器 |
| 操作 | 输入框 Enter 发送，Shift+Enter 换行，中文组词期间回车不发送。生成时发送按钮切换为停止，失败或中断后显示重试 |
| 滚动 | 距底部小于 48px 时跟随新内容。上翻后保持阅读位置，提供回到最新消息按钮 |
| 知识库检索开关 | 仅当 `GET /api/agent` 返回 `rag: true` 时渲染，位于输入区底部工具栏、发送按钮左侧，右侧保留发送与停止按钮，文案“知识库检索”。关闭态为中性色，开启态使用主操作色 #116b61，文字 13px。初始、刷新页面、切换会话和新建对话后均为关，不写 localStorage、不入库、不跨页面保留。生成中允许切换，只影响下一次发送。桌面 1280 与手机 390 均不溢出、不遮挡发送按钮，辅助提示仍可见；一行放不下时工具栏整体换到提示下一行 |
| 请求体规则 | `rag` 为 `true` 时，每次发送和重试都显式带 `use_rag`（开关关为 `false`，开为 `true`）；`rag` 为 `false` 或缺字段时不渲染开关，请求体省略 `use_rag`，不发送 `null`。同一轮的选择在发送时锁定，重试取当前选择和新的请求 ID |
| 能力探测 | 页面加载时请求 `GET /api/agent`。未完成时禁止发送并提示“正在检查知识库检索能力…”。网络错误、超时（10 秒）、非 2xx 或响应无法解析时不渲染开关、禁止发送，提示“无法确认知识库检索能力”并提供“重试检查”按钮，失败不缓存为 `rag: false`，重试成功后按实际 `rag` 处理。离线预览返回纯名称时按无检索能力处理 |
| 无障碍 | 图标按钮使用中文可访问名称。键盘可打开、选择、发送、停止和关闭。抽屉关闭后焦点回到触发按钮。开关为 `role="switch"`，带 `aria-checked` 与可访问名“知识库检索”，点击文字或按 Space、Enter 切换且不提交表单，`focus-visible` 可见，切换后焦点保持在开关上 |

首版只支持文本输入。助手 Markdown 每次展示只使用一条解析路径，禁止执行原始 HTML。当前使用 shadcn/ui、AI Elements 与 Streamdown 渲染助手回复。切换组件时保留同一事件协议、滚动行为和历史渲染结果。

## 6. 验收边界

- 原生对照需要比较消息、流式文本、工具列表和下一轮上下文。插件需要独立装配和多实例隔离验证。
- 嵌入式 PostgreSQL 验证 SQL、事务回滚、约束、状态恢复和去重。真实 PostgreSQL 另测 psycopg、独立连接、并发与持锁期间读历史。
- 生产模式浏览器测试必须经过 Next.js 代理，第二段放行前页面应显示第一段。桌面和手机均验证历史、键盘操作、停止、刷新及 Markdown。该生产模式浏览器测试由 CI `web-tests` 执行。
- 外部 Qdrant、真实模型、数据库服务与浏览器结果分别报告。执行步骤见 [AGENTS.md](AGENTS.md)，已验证范围见 [验收记录](docs/verification.md)。
