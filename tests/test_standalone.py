from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from agentscope.agent import Agent
from agentscope.message import Msg, TextBlock
from agentscope.tool import Toolkit

from plugins.audit_log import plugin as audit
from plugins.local_time import plugin as clock
from tests.models import DeterministicModel


class StandaloneTests(IsolatedAsyncioTestCase):
    async def test_native_plugins(self):
        with TemporaryDirectory() as directory:
            for index, zone in enumerate(["Asia/Shanghai", "America/New_York"]):
                log = Path(directory) / f"{index}.log"
                tool = clock.build(clock.Settings(timezone=zone))
                agent = Agent(
                    name="helper",
                    system_prompt="help",
                    model=DeterministicModel(),
                    toolkit=Toolkit(tools=[tool]),
                    middlewares=[audit.build(audit.Settings(output=log))],
                )
                with patch.object(clock, "datetime") as frozen:
                    frozen.now.return_value = datetime(2026, 1, 1, 12, tzinfo=UTC)
                    result = await (await agent.toolkit.get_tool("local_time")).call()
                self.assertIn(["20:00", "07:00"][index], result.content[0].text)
                await agent.reply(Msg(name="u", role="user", content=[TextBlock(text="secret")]))
                self.assertRegex(log.read_text(), r"^duration_ms=[0-9.]+ status=completed\n$")
