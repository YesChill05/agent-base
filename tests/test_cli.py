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

URL = "http://127.0.0.1:18080/v1"
HOST = "http://127.0.0.1:11434"
CLI_CODE = "from agentbase.cli import main;main()"
# provider: (credential, model, default key variable, default credential base_url)
TABLE = {
    "openai": ("OpenAICredential", "OpenAIChatModel", "OPENAI_API_KEY", None),
    "openai_responses": ("OpenAICredential", "OpenAIResponseModel", "OPENAI_API_KEY", None),
    "deepseek": ("DeepSeekCredential", "DeepSeekChatModel", "DEEPSEEK_API_KEY",
                 "https://api.deepseek.com"),
    "anthropic": ("AnthropicCredential", "AnthropicChatModel", "ANTHROPIC_API_KEY", None),
    "gemini": ("GeminiCredential", "GeminiChatModel", "GEMINI_API_KEY", None),
    "dashscope": ("DashScopeCredential", "DashScopeChatModel", "DASHSCOPE_API_KEY",
                  "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    "moonshot": ("MoonshotCredential", "MoonshotChatModel", "MOONSHOT_API_KEY",
                 "https://api.moonshot.cn/v1"),
    "minimax": ("MiniMaxCredential", "MiniMaxChatModel", "MINIMAX_API_KEY",
                "https://api.minimax.io/anthropic"),
    "zhipu": ("ZhipuCredential", "ZhipuChatModel", "ZHIPU_API_KEY",
              "https://open.bigmodel.cn/api/paas/v4"),
    "volcengine": ("VolcengineCredential", "VolcengineChatModel", "VOLCENGINE_API_KEY",
                   "https://ark.cn-beijing.volces.com/api/v3"),
    "xai": ("XAICredential", "XAIChatModel", "XAI_API_KEY", None),
    "ollama": ("OllamaCredential", "OllamaChatModel", None, None),
}
BASE_URL_PROVIDERS = [p for p in TABLE if p not in ("gemini", "xai", "ollama")]


def write_config(directory, **model):
    fields = {"provider": "openai", "name": "gpt-4o-mini", "api_key_env": "TEST_KEY", **model}
    path = Path(directory) / "agent.yaml"
    path.write_text("agent: {name: support, system_prompt: 你是客服助手。}\nmodel: "
                    + json.dumps(fields, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


class CLI(unittest.IsolatedAsyncioTestCase):
    def test_missing(self):
        env = dict(os.environ, OPENCODE_GO_API_KEY="", OTHER_SECRET="not-for-output")
        result = subprocess.run([sys.executable, "-c", "from agentbase.cli import main;main()"],
                                env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("缺少环境变量 OPENCODE_GO_API_KEY", result.stderr)
        output = result.stdout + result.stderr
        for value in (env["OTHER_SECRET"], "opencode.ai", "deepseek-v4.1-flash", "x-opencode-session",
                      "agent-base/0.1"):
            self.assertNotIn(value, output)

    def test_default_config(self):
        model = load_config("configs/agent.yaml").model
        self.assertEqual((model.provider, model.name, model.api_key_env, model.base_url),
                         ("openai", "deepseek-v4.1-flash", "OPENCODE_GO_API_KEY",
                          "https://opencode.ai/zen/go/v1"))
        self.assertEqual(model.client_kwargs, {"default_headers": {
            "x-opencode-session": "agent-base", "User-Agent": "agent-base/0.1"}})

    async def test_offline(self):
        agent = await assemble(load_config("configs/agent.yaml"), model=DeterministicModel())
        self.assertEqual((await agent.reply(user_message("你好"))).get_text_content(), "hello world")

    @unittest.skipUnless(os.getenv("RUN_REAL_MODEL") == "1", "RUN_REAL_MODEL")
    async def test_real_model(self):
        agent = await assemble(load_config("configs/agent.yaml"))
        self.assertTrue((await agent.reply(user_message("请回复 OK"))).get_text_content())


class Providers(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        keys = {"TEST_KEY": "dummy"}
        patcher = mock.patch.dict(os.environ, keys)
        patcher.start()
        self.addCleanup(patcher.stop)
        for _, _, name, _ in TABLE.values():
            if name:
                os.environ.pop(name, None)
        for name in ("OPENAI_BASE_URL", "DEEPSEEK_BASE_URL", "ANTHROPIC_BASE_URL"):
            os.environ.pop(name, None)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name

    def config(self, provider="openai", **model):
        model.setdefault("name", "dummy-model")
        return load_config(write_config(self.directory, provider=provider, **model))

    async def model(self, provider="openai", **model):
        return (await assemble(self.config(provider, **model))).model

    async def rejected(self, config, model=None):
        with self.assertRaises(ConfigurationError) as caught:
            await assemble(config, model=model)
        message = str(caught.exception)
        for value in (URL, HOST, "dummy", "ftp://x", "127.0.0.1"):
            self.assertNotIn(value, message)
        return message

    def run_cli(self, env=None, **model):
        path = write_config(self.directory, **{"api_key_env": "TEST_KEY", **model})
        return subprocess.run([sys.executable, "-c", CLI_CODE, "--config", str(path)],
                              env=dict(os.environ, **(env or {})), text=True, capture_output=True)

    async def test_table(self):
        self.assertEqual(set(PROVIDERS), set(TABLE))
        for provider, (credential, model_class, _, _) in TABLE.items():
            with self.subTest(provider=provider):
                model = await self.model(provider)
                self.assertEqual(type(model).__name__, model_class)
                self.assertEqual(type(model.credential).__name__, credential)

    async def test_ollama_needs_no_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            for key_env in (None, "TEST_KEY"):
                with self.subTest(api_key_env=key_env):
                    extra = {} if key_env is None else {"api_key_env": key_env}
                    model = await self.model("ollama", **extra)
                    self.assertIsNone(model.credential.host)

    async def test_default_key_variable(self):
        for provider, (_, _, name, _) in TABLE.items():
            if name is None:
                continue
            with self.subTest(provider=provider):
                os.environ.pop(name, None)
                config = load_config(write_config(
                    self.directory, provider=provider, name="dummy-model", api_key_env=None))
                self.assertEqual(await self.rejected(config), f"缺少环境变量 {name}")
                os.environ[name] = f"secret-{provider}"
                model = (await assemble(config)).model
                self.assertEqual(model.credential.api_key.get_secret_value(), f"secret-{provider}")
                os.environ[name] = ""
                self.assertEqual(await self.rejected(config), f"缺少环境变量 {name}")
                os.environ.pop(name)

    async def test_explicit_key_variable_wins(self):
        os.environ["ANTHROPIC_API_KEY"] = "other"
        os.environ["TEST_KEY"] = ""
        message = await self.rejected(self.config("anthropic", api_key_env="TEST_KEY"))
        self.assertEqual(message, "缺少环境变量 TEST_KEY")

    async def test_default_addresses(self):
        for provider, (_, _, _, default) in TABLE.items():
            if provider in ("gemini", "xai", "ollama"):
                continue
            with self.subTest(provider=provider):
                self.assertEqual((await self.model(provider)).credential.base_url, default)
        self.assertEqual((await self.model("xai")).credential.api_host, "api.x.ai")
        self.assertIsNone((await self.model("ollama")).credential.host)

    async def test_base_url_override(self):
        for provider in BASE_URL_PROVIDERS:
            with self.subTest(provider=provider):
                model = await self.model(provider, base_url=URL)
                self.assertEqual(model.credential.base_url, URL)
        for value in (URL + "/", "https://example.invalid", "http://x"):
            with self.subTest(value=value):
                self.assertEqual((await self.model(base_url=value)).credential.base_url, value)

    async def test_openai_client_address(self):
        model = await self.model(base_url=URL)
        self.assertEqual(str(model.client.base_url), URL + "/")
        model = await self.model()
        self.assertIsNone(model.credential.base_url)
        self.assertEqual(str(model.client.base_url), "https://api.openai.com/v1/")

    async def test_deepseek_address(self):
        model = await self.model("deepseek", name="deepseek-chat", base_url=URL)
        self.assertEqual(type(model).__name__, "DeepSeekChatModel")
        self.assertEqual(model.credential.base_url, URL)

    async def test_ollama_host(self):
        model = await self.model("ollama", host=HOST)
        self.assertEqual(model.credential.host, HOST)

    async def test_base_url_rejected(self):
        for provider in ("gemini", "xai", "ollama"):
            for model in (None, DeterministicModel()):
                with self.subTest(provider=provider, injected=model is not None):
                    message = await self.rejected(self.config(provider, base_url=URL), model)
                    self.assertIn("base_url", message)

    async def test_host_rejected(self):
        for provider in TABLE:
            if provider == "ollama":
                continue
            for model in (None, DeterministicModel()):
                with self.subTest(provider=provider, injected=model is not None):
                    message = await self.rejected(self.config(provider, host=HOST), model)
                    self.assertIn("host", message)

    async def test_invalid_prefix(self):
        for value in ("", "ftp://x", "HTTP://x", " http://x", "127.0.0.1:11434"):
            for model in (None, DeterministicModel()):
                with self.subTest(value=value, injected=model is not None):
                    message = await self.rejected(self.config(base_url=value), model)
                    self.assertIn("base_url", message)

    def test_invalid_type(self):
        cases = (("base_url", None), ("base_url", 1), ("base_url", True), ("base_url", [URL]),
                 ("host", 1), ("host", [HOST]), ("api_key_env", 1), ("api_key_env", "A-B"),
                 ("api_key_env", ""))
        for field, value in cases:
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError) as caught:
                    load_config(write_config(self.directory, **{field: value}))
                self.assertEqual(str(caught.exception), f"Invalid configuration fields model.{field}")

    def test_explicit_null(self):
        model = load_config(write_config(self.directory, api_key_env=None, host=None)).model
        self.assertIsNone(model.api_key_env)
        self.assertIsNone(model.host)

    async def test_unsupported_provider(self):
        for provider in ("other", "claude", "OpenAI", "gpt", ""):
            for extra in ({}, {"base_url": URL}, {"host": HOST}):
                for model in (None, DeterministicModel()):
                    with self.subTest(provider=provider, extra=extra, injected=model is not None):
                        message = await self.rejected(self.config(provider, **extra), model)
                        self.assertEqual(message, "不支持的供应商，请检查 model.provider")

    async def test_injected_model_kept(self):
        injected = DeterministicModel()
        agent = await assemble(self.config("anthropic", api_key_env="MISSING_TEST_KEY"), model=injected)
        self.assertIs(agent.model, injected)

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
        self.assertEqual(str(caught.exception), "模型客户端初始化失败，请检查 model 配置")
        self.assertNotIn(URL, str(caught.exception))
        self.assertNotIn("dummy", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_cli_exit_code(self):
        cases = ((dict(base_url=URL, api_key_env="MISSING_TEST_KEY"), "缺少环境变量 MISSING_TEST_KEY"),
                 (dict(provider="gemini", base_url=URL), "model.base_url"),
                 (dict(provider="xai", base_url=URL), "model.base_url"),
                 (dict(provider="ollama", base_url=URL), "model.base_url"),
                 (dict(provider="deepseek", name="deepseek-chat", host=HOST), "model.host"),
                 (dict(base_url="ftp://x"), "model.base_url"),
                 (dict(provider="other", base_url=URL), "model.provider"))
        for model, expected in cases:
            with self.subTest(model=model):
                result = self.run_cli(**model)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 2)
                self.assertIn(expected, result.stderr)
                for value in (URL, HOST, "dummy", "ftp://x"):
                    self.assertNotIn(value, output)

    async def test_client_kwargs_passthrough(self):
        options = {"timeout": 3, "custom": {"nested": ["x", 1]}}
        for provider in TABLE:
            for expected in (options, None):
                received = []

                def record(**kwargs):
                    received.append(kwargs)
                    return DeterministicModel()

                with self.subTest(provider=provider, client_kwargs=expected):
                    extra = {} if expected is None else {"client_kwargs": options}
                    with mock.patch.dict(PROVIDERS, {provider: (PROVIDERS[provider][0], record)}):
                        await assemble(self.config(provider, **extra))
                    self.assertEqual(len(received), 1)
                    self.assertIn("client_kwargs", received[0])
                    self.assertEqual(received[0]["client_kwargs"], expected)
                    self.assertEqual(received[0]["model"], "dummy-model")

    def test_client_kwargs_load(self):
        model = load_config(write_config(self.directory)).model
        self.assertIsNone(model.client_kwargs)
        for value in ({}, {"a": None}, {"a": {"b": [1, {"api_key": "nested"}]}}):
            with self.subTest(value=value):
                model = load_config(write_config(self.directory, client_kwargs=value)).model
                self.assertEqual(model.client_kwargs, value)

    def test_client_kwargs_invalid(self):
        path = Path(self.directory) / "bad.yaml"
        head = "agent: {name: support, system_prompt: x}\nmodel: {provider: openai, client_kwargs: "
        for value in ("[1, 2]", "x", "1", "true", "null", "{1: secret-value}", "{'': secret-value}",
                      "{null: secret-value}"):
            with self.subTest(value=value):
                path.write_text(head + value + "}\n", encoding="utf-8")
                with self.assertRaises(ValueError) as caught:
                    load_config(path)
                self.assertEqual(str(caught.exception),
                                 "Invalid configuration fields model.client_kwargs")

    async def test_client_kwargs_reserved(self):
        for key in ("api_key", "base_url", "host", "organization"):
            for value in ("x", "", None, "http://127.0.0.1:1"):
                for injected in (None, DeterministicModel()):
                    with self.subTest(key=key, value=value, injected=injected is not None):
                        config = self.config(client_kwargs={"timeout": 3, key: value})
                        message = await self.rejected(config, injected)
                        self.assertIn("client_kwargs", message)
                        self.assertIn(key, message)
                        self.assertNotIn("http://127.0.0.1:1", message)
        config = self.config(client_kwargs={"host": "x", "api_key": "y"})
        self.assertEqual(await self.rejected(config), "model.client_kwargs 不得包含保留键 api_key、host")

    async def test_client_kwargs_nested_reserved_allowed(self):
        client_kwargs = {"default_headers": {"api_key": "x", "host": "y"}, "timeout": 3}
        model = await self.model(client_kwargs=client_kwargs)
        self.assertEqual(type(model).__name__, "OpenAIChatModel")

    async def test_client_kwargs_applicability_first(self):
        config = self.config("gemini", base_url=URL, client_kwargs={"api_key": "x"})
        self.assertIn("base_url", await self.rejected(config))

    async def test_client_kwargs_openai_headers(self):
        headers = {"x-opencode-session": "agent-base", "User-Agent": "agent-base/0.1"}
        model = await self.model(client_kwargs={"default_headers": headers})
        for name, value in headers.items():
            self.assertEqual(model.client.default_headers[name], value)

    async def test_client_kwargs_rejected_by_sdk(self):
        config = self.config(client_kwargs={"unknown_param": "secret-value"})
        message = await self.rejected(config)
        self.assertEqual(message, "模型客户端初始化失败，请检查 model 配置")
        self.assertNotIn("unknown_param", message)
        self.assertNotIn("secret-value", message)

    def test_cli_client_kwargs(self):
        cases = ((dict(client_kwargs={"api_key": "x"}), "api_key"),
                 (dict(client_kwargs={"base_url": "http://127.0.0.1:1"}), "base_url"),
                 (dict(client_kwargs={"host": "x"}), "host"),
                 (dict(client_kwargs={"organization": "x"}), "organization"),
                 (dict(client_kwargs={"unknown_param": "secret-value"}), "模型客户端初始化失败"))
        for model, expected in cases:
            with self.subTest(model=model):
                result = self.run_cli(**model)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 2)
                self.assertIn(expected, result.stderr)
                if expected != "模型客户端初始化失败":
                    self.assertIn("client_kwargs", result.stderr)
                for value in ("http://127.0.0.1:1", "secret-value", "unknown_param", "dummy", '"x"'):
                    self.assertNotIn(value, output)

    def test_cli_default_key_missing(self):
        result = self.run_cli({"ANTHROPIC_API_KEY": ""}, provider="anthropic", name="dummy-model", api_key_env=None)
        self.assertEqual(result.returncode, 2)
        self.assertIn("缺少环境变量 ANTHROPIC_API_KEY", result.stderr)
        self.assertNotIn("dummy", result.stdout + result.stderr)
