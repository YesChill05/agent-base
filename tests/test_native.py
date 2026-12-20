from unittest import IsolatedAsyncioTestCase

from agentscope.agent import Agent
from agentscope.event import TextBlockDeltaEvent
from agentscope.message import Msg, TextBlock
from agentscope.tool import FunctionTool, Toolkit, ToolChunk

from agentbase import create_agent
from agentbase.config import PluginConfig
from tests.models import DeterministicModel


def ping() -> ToolChunk:
    """Check availability."""
    return ToolChunk(content=[TextBlock(text="pong")])


def user(text):
    return Msg(name="visitor", role="user", content=[TextBlock(text=text)])


class NativeTests(IsolatedAsyncioTestCase):
    async def conversation(self, factory):
        model = DeterministicModel()
        toolkit = Toolkit(tools=[FunctionTool(ping)])
        agent = factory(name="helper", system_prompt="help", model=model, toolkit=toolkit)
        self.assertIs(type(agent), Agent)
        self.assertIs(agent.model, model)
        self.assertIs(agent.toolkit, toolkit)
        deltas = [event.delta async for event in agent.reply_stream(user("first"))
                  if isinstance(event, TextBlockDeltaEvent)]
        result = await agent.reply(user("second"))
        context = [(msg.role, msg.get_text_content()) for msg in model.inputs[-1]]
        self.assertEqual(deltas, ["hello", " world"])
        self.assertIn(("assistant", "hello world"), context)
        self.assertIn(("user", "first"), context)
        return result.get_text_content(), deltas, await toolkit.get_tool_schemas(), context

    async def test_native(self):
        reference = await self.conversation(Agent)
        self.assertEqual(reference, await self.conversation(create_agent))

        def disabled(**options):
            return create_agent(plugins=[PluginConfig(name="local_time", enabled=False)], **options)

        self.assertEqual(reference, await self.conversation(disabled))
