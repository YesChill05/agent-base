from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from agentscope.agent import Agent
from agentscope.tool import FunctionTool, Toolkit

from agentbase import create_agent, create_agent_async
from agentbase.plugins import load_plugin
from agentbase.config import PluginConfig, load_config
from tests.models import DeterministicModel
from tests.test_native import ping, user


class PluginTests(IsolatedAsyncioTestCase):
    async def test_validation(self):
        time = PluginConfig(name="local_time")
        for plugins, field in [
            ([PluginConfig(name="unknown")], "unknown"),
            ([time, time], "local_time"),
            ([PluginConfig(name="local_time", settings={"timezone":"secret"})], "local_time.timezone"),
            ([PluginConfig(name="audit_log", settings={"outputs":"secret"})], "audit_log.outputs"),
        ]:
            with self.assertRaises(ValueError) as error:
                await create_agent_async(plugins=plugins)
            self.assertIn(field, str(error.exception))
            self.assertNotIn("secret", str(error.exception))
        with self.assertRaises(ValueError):
            PluginConfig(name="../secret")

    async def test_disabled(self):
        with patch("agentbase.plugins.load_plugin", side_effect=AssertionError):
            agent = create_agent(plugins=[PluginConfig(name="unknown", enabled=False)],
                                 name="helper", system_prompt="help", model=DeterministicModel())
            self.assertIs(type(agent), Agent)
            self.assertEqual((await agent.reply(user("test"))).get_text_content(), "hello world")

    async def test_collision(self):
        original = FunctionTool(ping, name="local_time")
        toolkit = Toolkit(tools=[original])
        with self.assertRaisesRegex(ValueError, "local_time"):
            await create_agent_async(plugins=[PluginConfig(name="local_time")], toolkit=toolkit)
        self.assertIs(await toolkit.get_tool("local_time"), original)

    async def test_independent_agents(self):
        base = Toolkit(tools=[FunctionTool(ping)])
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for index, zone in enumerate(["Asia/Shanghai", "America/New_York"]):
                config = root / f"{index}.yaml"
                log = root / f"{index}.log"
                config.write_text(f"""agent: {{name: support, system_prompt: help}}
plugins:
  - name: local_time
    settings: {{timezone: {zone}}}
  - name: audit_log
    settings: {{output: {log}}}
""")
                cfg = load_config(config)
                modules = {item.name: load_plugin(item.name) for item in cfg.plugins}
                with patch("agentbase.plugins.load_plugin", side_effect=modules.get):
                    agent = await create_agent_async(plugins=cfg.plugins, toolkit=base,
                        model=DeterministicModel(), **cfg.agent.model_dump())
                self.assertIsNone(await base.get_tool("local_time"))
                self.assertIs(await base.get_tool("ping"), await agent.toolkit.get_tool("ping"))
                schemas = str(await agent.toolkit.get_tool_schemas())
                self.assertNotIn("timezone", schemas)
                self.assertNotIn(str(log), schemas)
                tool = await agent.toolkit.get_tool("local_time")
                with patch.object(modules["local_time"], "datetime") as clock:
                    clock.now.return_value = datetime(2026, 1, 1, 12, tzinfo=UTC)
                    result = await tool.call()
                self.assertIn(["20:00", "07:00"][index], result.content[0].text)
                self.assertEqual((await agent.reply(user("secret"))).get_text_content(), "hello world")
            for log in root.glob("*.log"):
                self.assertNotIn("secret", log.read_text())
                self.assertEqual(len(log.read_text().splitlines()), 1)
            self.assertEqual(len(list(root.glob("*.log"))), 2)
