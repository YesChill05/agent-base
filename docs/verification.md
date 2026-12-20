# agent基座验收记录

2026-12-20 在 macOS、Python 3.12.16、AgentScope 2.0.13 和 Node.js 24 上执行。未找到原有 MyAgent 项目，在 Developer/agent基座 新建源码目录。仓库 YesChill05/agent-base 已启用 Git 与 GitHub Actions CI（python-tests、web-tests），基线 8d595531cef65b42309994f0e355450439eebe1d（AB-8 合并提交）的 main CI 为 success（run 50647361704）。[计划执行副本](PLAN.md)保留未完成的勾选项，桌面原件未改动。

## 实测

|阶段|文件与操作|结果|
|---|---|---|
|M1|pyproject.toml、uv.lock，执行 uv sync --locked，读取发布包版本，运行 tests/test_native.py|版本 2.0.13。原生、无插件和禁用插件两轮对照通过。能力覆盖详见 [矩阵](native-capabilities.md)|
|M2|tests/test_plugins.py、tests/test_standalone.py|5 项通过。另在只安装声明依赖的独立 uv 环境复制插件和测试，装配通过|
|M3|tests/test_cli.py、tests/test_rag.py|CLI 无凭据、离线对话、本地内存 QdrantStore 静态和工具检索通过。12 个官方模型 provider 配置与通用 client_kwargs 透传离线验证通过（不发网络请求）。外部 Qdrant 在 Qdrant 1.20.4 上 test_remote 通过（TEST_QDRANT_URL，只清理随机集合）。真实模型经 OpenCode Go deepseek-v4.1-flash（RUN_REAL_MODEL=1，base_url 与 client_kwargs）回复通过|
|M4|tests/test_storage.py、tests/test_api.py|5 项通过，包括工具上下文跨进程序列化、进程内流式与失败清理。真实 PostgreSQL 17.12 专用临时测试库上 4 项（test_resume、test_recovery、test_active_session_lock、test_postgres_api）全部通过|
|M5|web/src/api.test.ts、web/src/Chat.test.tsx、web/tests/chat.spec.ts|npm ci --offline、npm test 2 个文件 5 项通过、npm run build 通过（CI web-tests 同样通过）。npx playwright test tests/chat.spec.ts 在本地生产模式下 2 passed（1280、390 两个视口各 1 个用例），CI web-tests 执行该测试（含安装 Chromium 步骤）。布局、键盘焦点与 Next.js 代理实时性由生产模式浏览器测试覆盖|
|M6|tests/test_architecture.py|静态边界和发布包 RECORD 源码哈希检查 2 项通过。人工核对了按路径加载受信插件、Toolkit 复制和公开事件调用|

默认 Python 测试共 52 项，46 项通过，0 项失败，6 项跳过（未配置 TEST_DATABASE_URL、TEST_QDRANT_URL、RUN_REAL_MODEL）。配置 TEST_DATABASE_URL 后 50 项通过、2 项跳过。再加 TEST_QDRANT_URL 后 51 项通过、1 项跳过。设置 RUN_REAL_MODEL=1 后 52 项全部通过。真实 PostgreSQL、外部 Qdrant 与真实模型均已在 2026-12-20 实测通过。另行执行的嵌入式数据库测试 5 项通过。当前会话无 pytest，指定 pytest 命令无法启动。改用 unittest 运行同一批测试。网络权限限制导致 create-next-app、shadcn 注册表与 AI Elements 下载失败。手动搭建 Next.js，使用 Radix UI 与本地组件、marked 分词和 React 转义渲染。尚未换用计划指定的 shadcn/ui、AI Elements 与 Streamdown。

## 数据库复测

本机 Homebrew PostgreSQL 17.12 可连接。使用独立临时测试库完成实测：建库、运行 tests.test_storage 与 tests.test_api、dropdb，不读写业务库。

通过 tests/db/engine.mjs 启动 PGlite 0.4.3 内置的 PostgreSQL 17.5，加载 db/001_init.sql 两次，使用 tests/db/embedded.py 适配参数占位符和游标。测试调用项目 Storage 和 FastAPI，使用内存中的临时数据库。5 项均通过。

| 测试 | 验证内容 |
|---|---|
| test_resume | 快照续接、重复请求拒绝、会话内消息顺序 |
| test_recovery | 中断快照隔离、遗留 pending 恢复、配置版本冲突 |
| test_constraints | 顺序与请求唯一约束、状态检查、外键、级联删除 |
| test_api_resume | 重建 FastAPI 应用后继续对话，重复请求不再次调用模型，中文和特殊字符往返 |
| test_snapshot_failure_rolls_back_message | 强制快照写入失败，消息更新回滚，流以 error 结束，读取历史后恢复中断状态 |

嵌入式引擎共用单个连接。独立服务的 4 项测试为 test_resume、test_recovery、test_active_session_lock 和 test_postgres_api。上述 4 项独立服务测试均已用真实 PostgreSQL 17.12 实测通过。

## 重跑

在项目根目录执行。PG 必须指定独立测试库，测试会在其中建表并按本次会话 ID 清理。外部 Qdrant 测试仅使用随机测试集合。真实模型测试会发送一条简短请求并可能计费，需显式开启。

```bash
uv run --locked --extra rag python -m unittest discover -v
npm ci --prefix tests/db
uv run --locked --extra rag python -m unittest tests.db.embedded -v
# 联网后可使用 pytest
uv run --locked --extra rag --with pytest pytest -q
# 本地 .env 按需补充 TEST_DATABASE_URL、TEST_QDRANT_URL、RUN_REAL_MODEL=1
uv run --env-file .env --locked --extra rag python -m unittest discover -v
cd web
npm ci
npx vitest run src/api.test.ts
npm test
npm run build
npx playwright install chromium
npx playwright test tests/chat.spec.ts
```

Playwright 使用 8000 和 3219 两个空闲端口，构建时请保持 FASTAPI_ORIGIN 为默认值。测试自动启动 tests/browser_api.py 和 Next.js 生产服务，通过放行第二段响应验证首段是否提前可见。测试服务使用内存记录和确定性模型，数据库持久化由 Python 集成测试单独覆盖。
