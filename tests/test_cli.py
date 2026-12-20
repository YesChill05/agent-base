import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentscope.credential import OpenAICredential

from agentbase.cli import PROVIDERS, ConfigurationError, assemble, user_message
from agentbase.config import load_config
from tests.models import DeterministicModel

URL = "http://127.0.0.1:11434/v1"


def write_config(directory, **model):
    fields = {"provider": "openai", "name": "gpt-4o-mini", "api_key_env": "TEST_KEY", **model}
    path = Path(directory) / "agent.yaml"
    path.write_text("agent: {name: support, system_prompt: 你是客服助手。}\nmodel: "
                    + json.dumps(fields, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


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


class BaseURL(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"TEST_KEY": "dummy"})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("OPENAI_BASE_URL", "DEEPSEEK_BASE_URL"):
            os.environ.pop(name, None)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name

    def config(self, **model):
        return load_config(write_config(self.directory, **model))

    async def test_passthrough(self):
        model = (await assemble(self.config(base_url=URL))).model
        self.assertEqual(model.credential.base_url, URL)
        self.assertEqual(str(model.client.base_url), URL + "/")
        model = (await assemble(self.config())).model
        self.assertIsNone(model.credential.base_url)
        self.assertEqual(str(model.client.base_url), "https://api.openai.com/v1/")

    def test_invalid_value(self):
        for value in ("", "ftp://x", "HTTP://x", " http://x", "127.0.0.1:11434", None, 1, True, [URL]):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    load_config(write_config(self.directory, base_url=value))
                self.assertEqual(str(caught.exception), "Invalid configuration fields model.base_url")

    async def test_only_openai(self):
        config = self.config(provider="deepseek", name="deepseek-chat", base_url=URL)
        for model in (None, DeterministicModel()):
            with self.subTest(model=model):
                with self.assertRaises(ConfigurationError) as caught:
                    await assemble(config, model=model)
                self.assertIn("base_url", str(caught.exception))
                self.assertNotIn(URL, str(caught.exception))
                self.assertNotIn("dummy", str(caught.exception))
        unknown = self.config(provider="other", base_url=URL)
        with self.assertRaises(ConfigurationError) as caught:
            await assemble(unknown)
        self.assertIn("base_url", str(caught.exception))

    async def test_deepseek_unchanged(self):
        model = (await assemble(self.config(provider="deepseek", name="deepseek-chat"))).model
        self.assertEqual(type(model).__name__, "DeepSeekChatModel")

    async def test_key_required(self):
        os.environ["TEST_KEY"] = ""
        with self.assertRaises(ConfigurationError) as caught:
            await assemble(self.config(base_url=URL))
        self.assertEqual(str(caught.exception), "缺少环境变量 TEST_KEY")

    async def test_construction_failure_hidden(self):
        def fail(**kwargs):
            raise RuntimeError(f"{URL} dummy")

        with mock.patch.dict(PROVIDERS, {"openai": (OpenAICredential, fail)}):
            with self.assertRaises(ConfigurationError) as caught:
                await assemble(self.config(base_url=URL))
        self.assertNotIn(URL, str(caught.exception))
        self.assertNotIn("dummy", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_cli_exit_code(self):
        cases = (dict(base_url=URL, api_key_env="MISSING_TEST_KEY"),
                 dict(provider="deepseek", name="deepseek-chat", base_url=URL))
        for model in cases:
            with self.subTest(model=model):
                path = write_config(self.directory, **{"api_key_env": "TEST_KEY", **model})
                result = subprocess.run(
                    [sys.executable, "-c", "from agentbase.cli import main;main()", "--config", str(path)],
                    env=dict(os.environ), text=True, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn(URL, result.stdout + result.stderr)
                self.assertNotIn("dummy", result.stdout + result.stderr)
