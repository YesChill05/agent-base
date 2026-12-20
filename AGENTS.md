# agent基座开发指南

适用于本目录及子目录。默认使用中文交流和写文档。产品名为 **agent基座**，保留 Python 导入名与命令名 `agentbase`。

## 开始工作

1. 阅读 [README.md](README.md) 和 [DESIGN.md](DESIGN.md)，按任务查阅 [计划](docs/PLAN.md)、[插件说明](docs/plugins.md) 或 [原生能力矩阵](docs/native-capabilities.md)。
2. 核对当前目录、已有改动和锁文件。若已启用 Git，保留用户改动，只提交本次任务范围内的文件。不要把本机绝对路径写入项目代码。
3. 在根目录使用 Python 3.12 与 uv，前端在 web/ 使用 Node.js 24 与 npm。优先从锁文件安装。修改依赖时同步更新对应锁文件。
4. 先为变更添加或复现针对性测试，再改代码。修复后运行受影响的测试和下方适用的回归检查。

## 按任务定位代码

| 任务 | 主要文件 | 重点验证 |
|---|---|---|
| SDK 和装配 | src/agentbase/factory.py、config.py、plugins.py | 原生对照、参数透传、隔离、错误脱敏 |
| 新增插件 | plugins/插件名/plugin.py、requirements.txt、configs/agent.yaml | Settings、build、独立装配、禁用不导入与工具冲突 |
| 模型与 CLI | src/agentbase/cli.py、.env.example | 缺少凭据时只提示变量名，使用确定性模型验证对话 |
| 检索 | examples/native_rag.py、tests/test_rag.py | 静态输入与工具检索，区分内存和远程集合 |
| 存储与接口 | db/001_init.sql、src/agentbase/storage.py、api.py | 状态恢复、去重、事务、断连与中断 |
| 对话界面 | web/src/Chat.tsx、api.ts、app/、components/ | 分帧、请求隔离、中文输入、滚动、键盘与刷新恢复 |

## 代码边界

- 使用发布版 AgentScope 2.0.13 的公开接口。不改安装包，不导入私有模块，不读写私有字段，不替换框架方法，不另写推理循环。缺少公开扩展点时记录限制。
- 工厂返回原生 Agent。异步上下文中使用 create_agent_async 注册工具。插件不能反向导入 agentbase，不接受配置中的任意脚本路径。保持禁用项不导入、全部冲突检查通过后再注册。
- SQL 参数化执行。展示消息与 AgentState 快照分别存储。不得在事务提交前发 done。更改表结构时同时考虑已有数据库，CREATE TABLE IF NOT EXISTS 不会升级已有表。
- Next.js 的 page.tsx 保持服务端组件，交互放在 Chat.tsx。使用 TypeScript strict。组件不直接请求模型。调整事件格式时同步修改 Python、TypeScript、协议文档及两端测试。
- 凭据仅来自服务端环境变量。不得打印密钥、数据库连接串、完整 .env 或私有状态。示例只放变量名与本地占位值。当前服务仅面向本地单用户、单 worker。

## 验证命令

以下命令均从根目录执行。常规测试使用 unittest，可直接运行，无需另装 pytest。

### Python

```bash
uv sync --locked --extra rag
uv run --locked --extra rag python -m unittest discover -v
```

只跑相关模块时把 `discover -v` 替换为 `-v tests.test_storage tests.test_api` 等模块名。需要按实施计划使用 pytest 时，可在联网环境运行 `uv run --locked --extra rag --with pytest pytest -q`。

### 数据库

先运行可丢弃的嵌入式 PostgreSQL 测试。测试专用 Node 依赖独立锁定在 tests/db，不会进入 Web 或服务端依赖。测试进程退出后数据自动消失。

```bash
npm ci --prefix tests/db
uv run --locked --extra rag python -m unittest tests.db.embedded -v
```

再使用专用 PostgreSQL 测试库验证真实驱动与并发。确认 TEST_DATABASE_URL 指向独立测试库，避免使用业务库。测试会创建表，并按生成的会话 ID 删除自身记录。以下命令假设已经导出该变量。

```bash
test -n "$TEST_DATABASE_URL" && uv run --locked --extra rag python -m unittest -v tests.test_storage tests.test_api
```

嵌入式测试使用单连接和占位符适配器，无法证明 psycopg、多连接锁竞争或网络行为。生产存储层继续使用 PostgreSQL 与 psycopg。不要把测试适配器引入 src/。

### 前端

```bash
cd web
npm ci
npm test
npm run build
npx playwright test tests/chat.spec.ts
```

浏览器测试依赖本机 Chromium，缺少时运行 `npx playwright install chromium`。保持 FASTAPI_ORIGIN 为默认值，确保 8000 和 3219 端口空闲。测试会自行启动测试后端和生产模式 Next.js。CI 的 `web-tests` 在 Ubuntu 上执行 `npx playwright test tests/chat.spec.ts`，本地命令不变。

### 外部服务

- 远程检索测试通过 TEST_QDRANT_URL 指向测试服务。只清理本轮创建的随机集合。
- 真实模型测试需要显式设置 RUN_REAL_MODEL=1 和模型凭据，可能产生费用。日常回归使用 tests/models.py 中的确定性模型。
- 不要在输出中展示环境变量值。缺少服务或权限时记录实际失败阶段，继续运行不依赖该服务的测试。

## 交付检查

确认代码、测试和设计约束一致。涉及接口、配置、依赖或部署方式的改动同步更新对应文档。记录执行过的命令和通过、失败、跳过数量。分开报告离线、嵌入式数据库、外部服务和浏览器结果，仅在验收通过后勾选对应计划项。
