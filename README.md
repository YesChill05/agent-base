# agent基座

Python SDK、命令行和 Next.js 对话页共用原生 AgentScope 2.0.13。当前面向本机单用户，无鉴权。请只监听回环地址。项目从源码目录运行，Python 包和 CLI 名为 `agentbase`。

[设计规范](DESIGN.md) · [开发指南](AGENTS.md) · [验收记录](docs/verification.md)

## 启动命令行

安装 uv、Python 3.12，确保系统能加载 PostgreSQL 的 libpq。macOS 可通过 Homebrew 安装 PostgreSQL 17。下列命令在项目根目录执行。

```bash
uv python install 3.12
uv sync --locked
cp -n .env.example .env
# 在本机编辑 .env，填入 OPENCODE_GO_API_KEY
uv run --env-file .env agentbase --config configs/agent.yaml
```

已导出环境变量时可直接执行 `uv run agentbase --config configs/agent.yaml`。输入 `/exit` 退出。CLI 不需要数据库。服务端在 `configs/agent.yaml` 选择模型，切勿将密钥写入 YAML 或提交 .env。

`provider` 支持 `openai`、`openai_responses`、`deepseek`、`anthropic`、`gemini`、`dashscope`、`moonshot`、`minimax`、`zhipu`、`volcengine`、`xai`、`ollama`，区分大小写，其他值会失败。`api_key_env` 只填环境变量名，省略时使用该供应商的默认变量（如 `anthropic` 为 `ANTHROPIC_API_KEY`、`deepseek` 为 `DEEPSEEK_API_KEY`），显式设置优先，变量缺失或为空会失败。默认变量与各供应商可用字段见 [DESIGN.md](DESIGN.md) 第 2 节。切换供应商时需同步修改 `configs/agent.yaml` 中的 `api_key_env`，或删除该项改用默认变量。

`base_url` 仅 `openai`、`openai_responses`、`deepseek`、`anthropic`、`dashscope`、`moonshot`、`minimax`、`zhipu`、`volcengine` 可用，需以 `http://` 或 `https://` 开头并原样使用，例如 `openai` 指向 OpenRouter、vLLM 等 OpenAI 兼容端点时写到 `/v1` 前缀。`gemini`、`xai`、`ollama` 设置 `base_url` 会失败。`host` 仅 `ollama` 可用。

`client_kwargs` 是可选映射（键为非空字符串），原样透传给所选供应商的官方模型构造器，不解析、不改写键名，也不统一各 SDK 的语义，可用键以该供应商 SDK 的构造参数为准；OpenAI 兼容客户端用 `default_headers` 设置请求头。省略时为 `None`，非映射值（含显式 `null`）配置失败。顶层键 `api_key`、`base_url`、`host`、`organization` 为保留键，出现在 `client_kwargs` 中会装配失败（退出码 2，仅提示 `client_kwargs` 与键名，不回显值），请用 `api_key_env`、`base_url`、`host` 设置。SDK 不接受某个键时同样退出码 2，不输出参数值。请勿在 `client_kwargs` 中放密钥，包括请求头。

仓库默认配置使用 OpenCode Go 的 `deepseek-v4.1-flash`（OpenAI 兼容接口），密钥放在环境变量 `OPENCODE_GO_API_KEY`。该服务要求每个请求带 `x-opencode-session` 请求头与自定义 User-Agent，默认配置写入固定值 `agent-base`，不按会话动态生成：

```yaml
model:
  provider: openai
  name: deepseek-v4.1-flash
  api_key_env: OPENCODE_GO_API_KEY
  base_url: https://opencode.ai/zen/go/v1
  client_kwargs:
    default_headers:
      x-opencode-session: agent-base
      User-Agent: agent-base/0.1
```

OpenAI 兼容端点（vLLM 等不校验密钥的服务可在该变量中填任意非空占位值）：

```yaml
model:
  provider: openai
  name: <服务商的模型名>
  api_key_env: <环境变量名>
  base_url: <服务商 /v1 兼容地址>
```

Anthropic（密钥放在环境变量 `ANTHROPIC_API_KEY`）：

```yaml
model:
  provider: anthropic
  name: <模型名>
  api_key_env: ANTHROPIC_API_KEY
```

使用原生 Ollama 接口时选择 `ollama`，不需要密钥，`host` 省略时用 Ollama 客户端默认地址。它与 `provider: openai` 加兼容地址的方式不同，后者走 OpenAI 兼容接口，仍需非空的 `api_key_env` 变量：

```yaml
model:
  provider: ollama
  name: <本地模型名>
  host: http://127.0.0.1:11434
```

## 启动网页

启动 PostgreSQL 并确保当前用户有建库权限。默认 DATABASE_URL 为 postgresql:///agent_base。使用其他连接地址时，将 psql 命令和 .env 同步修改。

```bash
createdb agent_base
psql -v ON_ERROR_STOP=1 -d agent_base -f db/001_init.sql
uv run --env-file .env uvicorn agentbase.api:app --host 127.0.0.1 --port 8000 --workers 1
```

另开一个终端，在项目根目录执行下列命令。前端使用 Node.js 24 和 npm。

```bash
cd web
npm ci
npm run dev -- -H 127.0.0.1
```

打开 [本地对话页](http://127.0.0.1:3000)。生产模式执行 `npm run build && npm run start -- -H 127.0.0.1`。如需改代理地址，在 web/.env.local 中设置 FASTAPI_ORIGIN 并重新构建。请勿把模型密钥放到 web 目录。

后端通过 AGENT_CONFIG 选择 YAML 路径，默认 configs/agent.yaml。配置变更后重启，并创建新会话。会话历史和原生快照分别存储。生成失败或被中断时保留展示记录，下一次推理从上一次完整提交的状态继续。中断路由使用当前进程的任务表，只支持单 worker。请限制数据库和日志目录的访问权限。

## SDK 与可选检索

### 配置启用原生检索（CLI 与网页）

默认配置不含 `rag` 段，不导入检索依赖，也不连接向量服务。启用后 CLI 与网页使用同一装配入口，按以下步骤操作。

1. 安装检索依赖：`uv sync --locked --extra rag`。
2. 启动自己的 Qdrant 服务，在 `.env` 设置 `QDRANT_URL`（见 `.env.example`，地址须以 `http://` 或 `https://` 开头）。服务端按 `rag.url_env` 指定的变量名读取，默认 `QDRANT_URL`。
3. 在 `configs/agent.yaml` 增加 `rag` 段（文件中有注释示例）。`openai` 的密钥取自 `api_key_env`，省略时为 `OPENAI_API_KEY`；可选 `base_url`（须以 `http://` 或 `https://` 开头并原样使用），不接受 `host`。

   ```yaml
   rag:
     collection: manual
     mode: agentic            # 或 static，省略为 agentic
     embedding:
       provider: openai
       name: text-embedding-3-small
       dimensions: 1536
   ```

   `ollama` 不读取任何密钥，可选 `host`（省略时用 Ollama 默认地址），不接受 `base_url`。需自行运行 Ollama 并拉取向量模型：

   ```yaml
   rag:
     collection: manual
     embedding:
       provider: ollama
       name: nomic-embed-text
       dimensions: 768
   ```

   本版只支持 `openai` 与 `ollama` 两种向量供应商，不提供 `parameters`、`client_kwargs`。`provider`、`mode`、字段名和值有误时配置失败并指明字段，不回显值与密钥。
4. 入库：`uv run --env-file .env agentbase ingest <文档或目录>...`，可再加 `--config <路径>`（默认 `configs/agent.yaml`）。目录递归收集 `.md`、`.txt`，按相对路径排序，其他扩展忽略。每个文件统一换行并去首尾空白，按空行分段，超过 800 字符的段按 800 字符硬切，一块一条记录，来源为文件名（目录内为相对路径）。成功时最后一行输出 `files=<N> chunks=<M> collection=<名称>`。入库只追加，不清空、不删除、不去重，重复执行会产生重复记录；失败可能已写入部分文件。
5. 重启服务并新建会话，CLI 与网页即启用检索。`agentic` 提供 `search_knowledge` 工具由模型按需调用，`static` 在每轮推理前直接注入检索结果，不注册工具。`rag` 段参与配置版本，增删或修改后旧会话历史仍可读，继续发送需新建会话。

网页按次开关：配置了 `rag` 后，网页输入区底部、发送按钮左侧出现“知识库检索”开关，默认关，只有打开开关再发送，本轮才检索；关着发送时网页显式带 `use_rag: false`，即使服务端已配置 `rag` 也不检索。开关只保存在当前页面内存里，刷新页面、切换会话和新建对话后都回到关，生成中切换只影响下一次发送。未配置 `rag`（默认配置）时网页不显示开关，请求不带 `use_rag`。页面加载时会先检查检索能力：检查完成前不能发送；检查失败（网络错误、超时、服务返回错误或无法解析）时不显示开关、不能发送，点击“重试检查”重新探测，成功后按实际能力显示。CLI 不受影响，配置了 `rag` 即检索。

按请求开关（API）：`GET /api/agent` 返回 `{"name": ..., "rag": <是否已配置 rag>}`。`POST /api/sessions/{sid}/reply` 的请求体可带可选布尔 `use_rag`：省略或 `null` 沿用配置（已配置 `rag` 即检索，CLI 与旧调用方行为不变）；`false` 本轮不检索，即使已配置 `rag` 也不装配检索、不调用向量模型、不连接 Qdrant；`true` 本轮检索，未配置 `rag` 时返回 HTTP 400 `{"detail": "未配置 RAG"}`，不写入会话、不返回流。非布尔值返回 422。同一会话不同轮次可以不同。

入库与检索必须使用同一向量模型和维度。更换模型或维度时请使用新的 `collection` 重新入库，不会自动重建。移除 `rag` 段并重启即回到未启用状态，已写入的向量不会被撤销。

退出码：用法错误、缺少 `rag` 配置、缺少环境变量或缺少 `rag` 依赖为 2，提示不含配置值与密钥；路径不存在、没有有效文本或向量服务失败为 1，只输出通用提示。本命令不做知识库管理，也不支持删除、重建或浏览集合。

### 手工装配（SDK）

参见 [插件示例](docs/plugins.md) 和 [原生能力](docs/native-capabilities.md)。无插件时可直接调用 `agentbase.create_agent(**options)`。异步环境使用 `await agentbase.create_agent_async(...)` 注册工具。

```bash
uv sync --locked --extra rag
```

启动自己的 Qdrant 服务，在环境变量 QDRANT_URL 指向服务地址。使用与入库相同的官方向量模型、维度和现有集合。以下代码在异步函数中执行，embedding_model 和 options 由调用者提供。常规 CLI 和网页默认不连接向量服务。

```python
import os
from agentscope.tool import Toolkit
from examples.native_rag import native_rag
from agentbase import create_agent_async

rag = native_rag(os.environ["QDRANT_URL"], "manual", embedding_model, "agentic")
tools = Toolkit()
for tool in await rag.list_tools():
    await tools.add_tool(tool)
agent = await create_agent_async(**options, toolkit=tools, middlewares=[rag])
```

静态注入将 mode 改为 static。验收命令、服务依赖和当前缺口见 [验收记录](docs/verification.md)。
