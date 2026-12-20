import os
import subprocess
import sys
import unittest

from agentbase.cli import assemble, user_message
from agentbase.config import load_config
from tests.models import DeterministicModel


class CLI(unittest.IsolatedAsyncioTestCase):
    def test_missing(self):
        env = dict(os.environ, OPENAI_API_KEY="", OTHER_SECRET="not-for-output")
        result = subprocess.run([sys.executable, "-c", "from agentbase.cli import main;main()"],
                                env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("OPENAI_API_KEY", result.stderr)
        self.assertNotIn(env["OTHER_SECRET"], result.stdout + result.stderr)

    async def test_offline(self):
        agent = await assemble(load_config("configs/agent.yaml"), model=DeterministicModel())
        self.assertEqual((await agent.reply(user_message("你好"))).get_text_content(), "hello world")

    @unittest.skipUnless(os.getenv("RUN_REAL_MODEL") == "1", "RUN_REAL_MODEL")
    async def test_real_model(self):
        agent = await assemble(load_config("configs/agent.yaml"))
        self.assertTrue((await agent.reply(user_message("请回复 OK"))).get_text_content())
