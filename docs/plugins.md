# 本地插件

仅允许管理员维护源码目录中的 `plugins/<name>/plugin.py` 和 YAML。加载器会执行启用模块的 Python 代码，没有沙箱。名称使用 ASCII 标识符，拒绝路径和软链接。请从源码或可编辑安装运行，普通 wheel 不包含根目录插件。

每个插件在自己的目录声明 `requirements.txt`，导出禁止额外字段的 Pydantic `Settings` 和同步 `build(settings)`。返回单个原生 `ToolBase` 或 `MiddlewareBase`。工厂按 YAML 顺序追加中间件，工具名称校验完成后统一注册。启用插件时复制工具注册表，保留调用方工具和 MCP 客户端，若工具有会话状态，请为每个会话分别构造。无插件时原样调用 Agent。

在 `configs/agent.yaml` 中修改并重启即可生效。日志路径相对工作目录，INFO 记录每次回复的耗时、结果状态，ERROR 只记录未正常完成的回复。时间插件使用系统时区数据库。

```yaml
plugins:
  - name: audit_log
    enabled: false
    settings:
      output: ./logs/ny.log
      level: ERROR
  - name: local_time
    settings:
      timezone: America/New_York
```

基座同步代码使用 `create_agent(plugins=config.plugins, **options)`。已在事件循环内时使用 `await create_agent_async(plugins=config.plugins, **options)`，因为 Toolkit.add_tool 是异步接口。

## 单独装配

复制 plugins 目录并按两份 requirements.txt 安装依赖。在调用方提供原生聊天模型后即可直接运行。

```python
from agentscope.agent import Agent
from agentscope.tool import Toolkit
from plugins.audit_log import plugin as audit
from plugins.local_time import plugin as clock


def support(model):
    tool = clock.build(clock.Settings(timezone="Asia/Shanghai"))
    log = audit.build(audit.Settings(output="logs/support.log"))
    return Agent(name="support", system_prompt="你是客服助手。", model=model,
                 toolkit=Toolkit(tools=[tool]), middlewares=[log])
```

独立验证只需另复制 tests 下的 __init__.py、models.py 和 test_standalone.py，在新目录执行 `python -m unittest tests.test_standalone`。测试使用固定 UTC 时间和离线模型。
