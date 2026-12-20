> agent基座 · 2026-12-20 执行副本。原始背景见下文，实际状态见 [验收记录](verification.md)。Qdrant 检索勾选仅指本地内存模式。

# MyAgent｜AgentScope 基座与 TypeScript 前端实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让开发者直接使用原生 AgentScope Agent，通过配置复用增强插件，让用户从 TypeScript 界面使用同一套 Agent。

**Architecture:** Python 负责装配，AgentScope 负责推理、工具调用和状态。SDK、CLI 和 Web 共用装配入口；PostgreSQL 保存业务数据，Qdrant 供原生 RAG 使用。

**Tech Stack:** Python 3.12、uv、AgentScope 2.0.13、Pydantic、YAML、pytest、PostgreSQL、Qdrant。前端使用 Next.js（App Router）、React、TypeScript、Tailwind CSS、shadcn/ui、AI Elements、Lucide React 和 Streamdown；建议 Web API 使用 FastAPI。

---

日期：2026-12-20 · 当前状态：开发暂停，本文为实施计划。已有 `pyproject.toml`、`uv.lock`、`.venv/` 和 `src/myagent/__init__.py`。CLI 已声明入口，尚无实现。以下勾选项仅在对应验收通过后更新。

## 1. 架构边界

```mermaid
flowchart LR
  UI[TypeScript 界面] --> API[Python Web API]
  API --> PG[(PostgreSQL)]
  API --> F[装配入口]
  CLI[CLI / SDK] --> F
  CFG[YAML 配置] --> F
  F --> P[独立插件工厂]
  P --> O[官方工具及中间件]
  O --> A[原生 Agent]
  F --> A
  A --> R[RAGMiddleware / KnowledgeBase]
  R --> Q[QdrantStore]
  Q --> V[(Qdrant)]
```

| 决策 | 可验证的约束 |
|---|---|
| 原生功能完整 | 工厂返回 `type(agent) is Agent`；接受官方构造参数，保留调用方提供的工具、中间件、状态和模型。SDK 可直接使用全部官方模块。界面不要求逐个复刻原生 API。 |
| 零侵入 | 使用发布包；禁止修改源码、Fork、运行时替换、私有导入、读写私有字段及自行实现推理循环。没有公开扩展点时记录缺口，停止该项增强。 |
| 插件可复用 | 插件只依赖官方公开接口、自己的配置及声明的依赖。脱离 `myagent` 也能注册到原生 Agent。基座不提供自定义行为钩子。 |
| 配置可控 | 插件自带参数模型和示例。每个 Agent 独立实例化，禁用项不加载。密钥只在服务端从环境变量读取。 |
| 数据职责 | PG 存业务记录；向量仅用官方 `QdrantStore`。未配置知识库时不连接 Qdrant。首版不做 pgvector、自研 RAG、知识库管理平台或运行时热插拔。 |

## 2. 文件与职责

| 计划路径 | 责任 |
|---|---|
| `src/myagent/factory.py`、`src/myagent/__init__.py` | 原生 Agent 工厂与 SDK 导出 |
| `src/myagent/config.py`、`src/myagent/plugins.py` | 配置校验、按顺序加载受信本地插件、检查冲突 |
| `plugins/audit_log/plugin.py`、`plugins/local_time/plugin.py` | 可脱离基座使用的中间件和工具示例 |
| `configs/agent.yaml`、`.env.example`、`src/myagent/cli.py` | 启动参数、环境变量名、命令行对话 |
| `examples/native_rag.py` | 原生 RAG 组装示例，不改框架实现 |
| `db/001_init.sql`、`src/myagent/storage.py`、`src/myagent/api.py` | PG 表结构、持久化、Web 接口 |
| `web/src/app/layout.tsx`、`web/src/app/page.tsx`、`web/src/api.ts`、`web/src/Chat.tsx` | Next.js 根布局、对话页、类型化请求、流式对话 |
| `web/src/components/ui/`、`web/src/components/ai-elements/` | 分别放置 shadcn/ui 基础组件和 AI Elements 对话组件，组件不直接请求 Agent 服务 |
| `README.md`、`docs/native-capabilities.md`、`docs/plugins.md` | 运行手册、原生能力矩阵、插件开发约束 |

## 3. 实施顺序与验收

### M1 · 建立原生对照组

- [x] 在项目根目录执行 `uv sync --locked`、`uv run python -c "from importlib.metadata import version; print(version('agentscope'))"`，预期打印 `2.0.13`。
- [x] 先在 `tests/test_native.py` 用官方 `ChatModelBase` 的确定性测试实现，分别运行原生构造和工厂构造。对比最终消息、流式文本、工具列表与下一轮上下文，忽略随机 ID 和时间戳。
- [x] 实现 `src/myagent/factory.py`。无插件分支直接透传，禁止用项目维护的参数白名单过滤原生选项。

```python
from agentscope.agent import Agent

def create_agent(**agent_options) -> Agent:
    return Agent(**agent_options)
```

- [x] 在 `docs/native-capabilities.md` 按发布包公开导出逐项登记：Agent、模型、消息、格式化、工具、权限、状态、事件、上下文、中间件、MCP、Skill、RAG、Embedding、工作空间、流水线、SOP、凭据、分类、语音、实时交互、应用与终端。逐项标明依赖、入口、验证方法及实际验证级别；只验证导入不得记作服务联调通过。
- [ ] `uv run pytest tests/test_native.py -q` 通过后进入 M2。

### M2 · 配置驱动的独立插件

`configs/agent.yaml` 示例（基座格式，不是官方配置语法）：

```yaml
agent:
  name: support
  system_prompt: 你是客服助手。
plugins:
  - name: audit_log
    enabled: true
    settings:
      level: INFO
      output: ./logs/support.log
  - name: local_time
    enabled: true
    settings:
      timezone: Asia/Shanghai
```

- [x] 在 `tests/test_plugins.py` 覆盖未知名称、重复启用、无效时区、拼错的参数、工具重名和禁用项不导入。错误应指出插件和字段，不输出密钥。
- [x] `config.py` 用 `yaml.safe_load` 读取，插件 `Settings` 使用 Pydantic 且禁止额外字段。模块按 `plugins/<name>/plugin.py` 发现，名称限制为受信目录内的合法标识符。配置不得指定任意脚本路径。
- [x] `plugins.py` 调用模块的 `build(settings)`，只接受官方类型。首批支持 `MiddlewareBase` 和 `ToolBase`；其他原生组件仍可经 SDK 原样传入。先校验全部冲突再注册；保留原中间件顺序并依 YAML 顺序追加，工具经 `Toolkit.add_tool()` 注册。不同 Agent 不共用可变 Toolkit。
- [x] 审计插件使用 `MiddlewareBase.on_reply`，逐条透传事件，只记录耗时和结果状态；时间插件用 `FunctionTool` 绑定已校验的时区。用 `Toolkit.get_tool_schemas()` 确认模型不能传入 `timezone` 或日志路径。
- [x] 使用上海、纽约两份配置和固定 UTC 时间运行两个 Agent，验证输出不同、审计文件互不串写。将两个插件单独放入只安装声明依赖的环境，直接装配到官方 Agent，再执行一次测试。
- [ ] `uv run pytest tests/test_native.py tests/test_plugins.py -q` 全通过。关闭全部插件后与 M1 对照结果一致。

### M3 · CLI 和原生 RAG

- [x] 在 `src/myagent/cli.py` 实现 `uv run myagent --config configs/agent.yaml`。模型供应商和模型名由配置指定，凭据从环境变量读取。使用官方模型和 `Msg`，复用 M2 装配入口。缺少凭据时提示变量名并退出；在 `tests/test_cli.py` 验证无密钥泄露。
- [x] 在 `pyproject.toml` 的 `rag` 可选依赖组声明 `agentscope[vdb-qdrant]==2.0.13`，更新 `uv.lock`，运行 `uv sync --extra rag`。在 `.env.example` 列出 `QDRANT_URL` 和 `DATABASE_URL`，不填真实凭据。
- [x] `examples/native_rag.py` 接收调用方的官方向量模型和现有集合；向量维度及模型必须与入库时一致。以下代码只使用发布包的公开构造参数：

```python
from agentscope.middleware import RAGMiddleware
from agentscope.rag import KnowledgeBase, QdrantStore

def native_rag(url, collection, embedding_model, mode):
    kb = KnowledgeBase(
        name=collection, description="产品手册",
        embedding_model=embedding_model,
        vector_store=QdrantStore(url=url), collection=collection,
    )
    return RAGMiddleware(
        knowledge_bases=[kb],
        parameters=RAGMiddleware.Parameters(mode=mode),
    )
```

- [x] `tests/test_rag.py` 在独立测试集合写入带唯一标识的文本。`static` 验证首轮模型输入包含该标识；`agentic` 将 `await middleware.list_tools()` 返回的工具通过官方 Toolkit 注册，验证调用 `search_knowledge` 命中同一文本。测试后只清理测试集合。
- [ ] `uv run pytest tests/test_cli.py tests/test_rag.py -q`。单独记录 Qdrant 实际联调结果；停止 Qdrant 后，未启用 RAG 的 CLI 仍能对话。

### M4 · PostgreSQL 与 Web 接口

建议先支持本地单用户运行。部署为多人服务前需另行确认身份和数据隔离策略。以下为项目接口设计，不改变官方 Agent 的调用方式。

- [ ] `db/001_init.sql` 建立 `sessions`（ID、创建时间、配置版本、原生状态快照）和 `messages`（会话外键、顺序号、角色、内容、状态、请求 ID）。约束同一会话顺序号唯一，重复请求不得重复执行。
- [x] `src/myagent/storage.py` 使用参数化 SQL。区分展示历史与原生状态；用官方 `AgentState` 的公开序列化和恢复能力做跨进程往返测试。不得只恢复聊天文本就宣称工具上下文已恢复。
- [ ] `src/myagent/api.py` 复用工厂，按会话串行执行 `Agent.reply_stream()`，映射公开事件。前端调用 `fetch` 读取 POST 响应流，后端不转发私有状态、密钥或模型内部推理。

| 接口 | 响应及行为 |
|---|---|
| `POST /api/sessions` | 新会话 ID，绑定当前配置版本 |
| `GET /api/sessions` | 按最近活动时间排序的会话摘要 |
| `GET /api/sessions/{id}/messages` | 按顺序号返回消息及完成状态 |
| `POST /api/sessions/{id}/reply` | 请求体 `{request_id, text}`，返回 `application/x-ndjson`，每行一个事件 |
| `POST /api/sessions/{id}/interrupt` | 调用官方 `interrupt_reply()`，标记中断，不将半条回复当作已完成 |

- [ ] 在独立 PG 测试库执行 `uv run pytest tests/test_storage.py tests/test_api.py -q`。覆盖重启续聊、不同会话并发、重复发送、断开连接、消息顺序和不可用数据库。数据库未成功提交时不能发送成功事件。

### M5 · TypeScript 前端

**首版仅交付对话、流式回复和历史会话。** TypeScript 开启 `strict`，基础组件使用 [shadcn/ui](https://ui.shadcn.com/docs/installation/next)，图标统一从 [Lucide React](https://lucide.dev/guide/packages/lucide-react) 按需导入。插件和 Agent 参数继续通过服务端配置管理。

```text
┌─────────────────┬────────────────────────────────────────┐
│ ＋ 新建会话      │ 当前 Agent · 连接状态                  │
│ 搜索历史会话     ├────────────────────────────────────────┤
│ 今天            │ 用户消息                                │
│   产品手册问答   │ 助手回复（逐步显示）                    │
│ 昨天            │ 正在回复 / 错误与重试                   │
│   项目讨论       ├────────────────────────────────────────┤
│                 │ 输入消息…            [停止] [发送]      │
└─────────────────┴────────────────────────────────────────┘
```

- [ ] 在项目根目录执行 `npx create-next-app@latest web --ts --tailwind --eslint --app --src-dir --use-npm --import-alias "@/*" --yes`，保留 `web/package-lock.json`。在 `web/` 运行 `npm run dev` 验证首页。
- [x] `web/src/app/page.tsx` 保持为服务端组件，渲染以 `"use client"` 开头的 `web/src/Chat.tsx`。客户端负责输入、历史切换和流式读取。通过 `web/next.config.ts` 的 `rewrites()` 将 `/api/:path*` 转发至 FastAPI 的 `/api/:path*`，后端地址读取服务端环境变量 `FASTAPI_ORIGIN`，本地为 `http://127.0.0.1:8000`。Agent 执行和会话持久化仍由 Python 负责。
- [ ] 在 `web/` 运行 `npm install lucide-react`、`npx shadcn@latest init` 和 `npx shadcn@latest add button input scroll-area sheet tooltip`。组件放在 `web/src/components/ui/`，全局样式放在 `web/src/app/globals.css`。
- [ ] 按 [AI Elements](https://ai-sdk.dev/elements) 安装指南，在 `web/` 执行 `npx ai-elements@latest add conversation message prompt-input`。通过 `MessageResponse` 使用 [Streamdown](https://streamdown.ai/) 渲染助手回复，不对同一段文本重复解析 Markdown。仅启用文本输入。
- [ ] 在 `npm run build` 和 `npm run start` 启动的生产模式下，经 Next.js 请求分两段延迟返回的测试回复。断言第二段发出前页面已显示第一段，验证代理没有缓冲整条回复。

| 使用位置 | 组件及职责 | Lucide 图标 |
|---|---|---|
| 新建与筛选历史会话 | `Button`、`Input`、`ScrollArea`，手机端用 `Sheet` 打开历史栏 | `SquarePen`、`Search`、`PanelLeft` |
| 对话与滚动 | AI Elements `Conversation`、`Message`；用户上翻时暂停自动跟随 | `ArrowDown` |
| 输入与发送 | AI Elements `PromptInput`、`PromptInputTextarea`、`PromptInputSubmit` | `Send` |
| 流式回复、停止与重试 | `MessageResponse` 渲染 Markdown；shadcn/ui `Button`、`Tooltip` 提供操作 | `LoaderCircle`、`Square`、`RefreshCw` |

- [ ] 给纯图标按钮提供中文 `aria-label`；用键盘验证能打开历史栏、选择会话、发送及停止回复，关闭抽屉后焦点回到触发按钮。
- [x] 在 `web/src/api.ts` 定义事件类型，按换行分帧，使用流式 UTF-8 解码，保留未完成行。终态只允许出现一次。

```ts
export type ReplyEvent =
  | { type: "delta"; text: string }
  | { type: "done"; messageId: string }
  | { type: "interrupted" }
  | { type: "error"; message: string };
```

- [ ] `web/src/Chat.tsx` 消费 `ReplyEvent`，按会话 ID 和请求 ID 将 `delta.text` 累加到对应助手消息，再传给 `MessageResponse`。历史消息复用相同组件。沿用 FastAPI 的 NDJSON 协议，AI Elements 只负责展示和输入，推理仍由 AgentScope 执行。
- [ ] 实现新建、切换、筛选历史、停止和重试。中文输入法组词时回车不发送，Shift+Enter 换行。窄屏收起历史栏。
- [ ] 在 `web/tests/chat.spec.ts` 将 Markdown 列表和代码块拆成多个事件发送，验证流式显示不重复、上翻时不强制滚到底部、完成后刷新可恢复相同内容和格式。
- [ ] `web/src/api.test.ts` 用 Vitest 验证多行同包、跨包中文、错误及中断；`web/tests/chat.spec.ts` 用 Playwright 验证桌面和手机宽度下发送、停止、刷新恢复、切换会话。安装测试依赖后在 `web/` 依次执行 `npx vitest run src/api.test.ts`、`npm run build`、`npx playwright test tests/chat.spec.ts`，要求全部通过。

### M6 · 交付检查

- [x] `tests/test_architecture.py` 检查私有导入、对框架对象的运行时替换、插件反向依赖基座。对比安装包 `RECORD` 中有哈希的官方源码与运行后文件；结合人工审查动态调用，静态扫描不能独自证明零侵入。
- [ ] `uv run --locked --extra rag pytest -q`，分别报告离线、PG、Qdrant、真实模型测试的通过、失败和跳过项。`web/` 执行 `npm ci`、`npm run build` 和 M5 测试。未运行的集成项不计为通过。
- [x] `README.md` 记录从空环境启动、配置模型、连接 PG、可选 Qdrant、CLI 与前端启动命令；`docs/plugins.md` 给出独立装配、参数变更和禁用示例。
- [ ] 每个里程碑通过后记录命令、结果及对应文件。若项目已启用 Git，每个里程碑分别提交，只包含本阶段变更。

**交付判断：** 原生对照、插件独立复用、PG 续聊、原生 Qdrant 检索、TypeScript 浏览器流程分别提供实测结果。升级 AgentScope 时重新核对公开 API 和能力矩阵，重跑以上验收。

## 4. 后续方向：企业知识库（不纳入首版验收）

首版保留 M3 的原生 RAG 能力。启动企业知识库阶段后，再按以下场景引入依赖和接口。

| 场景 | 方案 | 验收示例 |
|---|---|---|
| 回答溯源 | AI Elements `Sources` 展示来源，`InlineCitation` 定位原文。后端提供文档 ID、版本、分块 ID 和可用的页码或章节。 | 点击引用能打开对应版本的原文片段；检索命中但未引用的材料不标为回答依据。 |
| 文档管理 | shadcn/ui + TanStack Table 管理列表、筛选和索引状态；按需引入 React Dropzone、React-PDF。 | 上传 PDF 后能查看索引进度、预览文档并定位分块。 |
| 检索与权限 | 由服务端按用户、部门与 Agent 的授权交集确定检索范围，通过官方知识库接口限制集合及元数据过滤条件。 | 两个部门检索同一问题，未授权片段不得进入模型上下文、来源列表或原文预览；权限撤销后再次访问原文被拒绝。 |

PostgreSQL 保存授权、文档版本及索引状态；Qdrant 保存向量和检索元数据；原始文件按需采用 S3 或 MinIO。新增 Agent 行为仍须封装为可配置、可独立复用的插件，只使用 AgentScope 公开接口。

参考：[AgentScope 2.0.13 发布包](https://pypi.org/project/agentscope/2.0.13/) · [官方文档](https://docs.agentscope.io/) · [Qdrant 快速开始](https://qdrant.tech/documentation/quickstart/) · [PostgreSQL 文档](https://www.postgresql.org/docs/)
