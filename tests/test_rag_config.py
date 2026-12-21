import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import AsyncMock
from uuid import uuid4

from agentscope.agent import Agent
from agentscope.embedding import OllamaEmbeddingModel, OpenAIEmbeddingModel
from agentscope.tool import FunctionTool

from agentbase import rag
from agentbase.api import create_app
from agentbase.cli import ConfigurationError, assemble, main, user_message
from agentbase.config import Config, load_config
from tests.models import DeterministicModel
from tests.test_api import Memory, client
from tests.test_native import ping

QDRANT = "http://127.0.0.1:16333"
OPENAI_HOST = "http://127.0.0.1:18080/v1"
OLLAMA_HOST = "http://127.0.0.1:11434"
SECRET = "secret-rag-value"
CLI_CODE = "from agentbase.cli import main;main()"
# sha256 of the serialized configs/agent.yaml before the rag section existed (AB-11 baseline 805393b)
BASELINE_VERSION = "715d598d6638238cb4cc7e6f4e1d3807b1768a059e03b7e8ea681ff59bee0dfc"
OPENAI_RAG = {"collection": "manual",
              "embedding": {"provider": "openai", "name": "embed-small", "dimensions": 8}}
OLLAMA_RAG = {"collection": "manual", "mode": "static", "url_env": "TEST_QDRANT",
              "embedding": {"provider": "ollama", "name": "embed-local", "dimensions": 4,
                            "host": OLLAMA_HOST}}


def write_config(directory, rag=None, plugins=None, name="agent.yaml"):
    data = {"agent": {"name": "support", "system_prompt": "你是客服助手。"},
            "model": {"provider": "openai", "name": "dummy-model", "api_key_env": "TEST_KEY"}}
    if rag is not None:
        data["rag"] = rag
    if plugins is not None:
        data["plugins"] = plugins
    path = Path(directory) / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def with_embedding(**fields):
    return {**OPENAI_RAG, "embedding": {**OPENAI_RAG["embedding"], **fields}}


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"TEST_KEY": "dummy", "QDRANT_URL": QDRANT,
                                               "OPENAI_API_KEY": SECRET, "TEST_QDRANT": QDRANT})
        patcher.start()
        self.addCleanup(patcher.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name

    def config(self, rag=None, plugins=None):
        return load_config(write_config(self.directory, rag, plugins))


class Validation(Base):
    def test_default_config_unchanged(self):
        config = load_config("configs/agent.yaml")
        self.assertIsNone(config.rag)
        dumped = config.model_dump_json()
        self.assertNotIn("rag", json.loads(dumped))
        self.assertEqual(hashlib.sha256(dumped.encode()).hexdigest(), BASELINE_VERSION)

    def test_omitted_equals_null(self):
        self.assertIsNone(self.config().rag)
        path = Path(self.directory) / "null.yaml"
        path.write_text("agent: {name: support, system_prompt: x}\nrag: null\n", encoding="utf-8")
        self.assertIsNone(load_config(path).rag)
        self.assertNotIn("rag", Config(agent={"name": "a", "system_prompt": "b"}).model_dump())

    def test_valid(self):
        openai = self.config(OPENAI_RAG).rag
        self.assertEqual((openai.collection, openai.mode, openai.url_env), ("manual", "agentic", "QDRANT_URL"))
        self.assertEqual((openai.embedding.provider, openai.embedding.name, openai.embedding.dimensions),
                         ("openai", "embed-small", 8))
        self.assertEqual((openai.embedding.api_key_env, openai.embedding.base_url, openai.embedding.host),
                         (None, None, None))
        ollama = self.config(OLLAMA_RAG).rag
        self.assertEqual((ollama.mode, ollama.url_env, ollama.embedding.provider, ollama.embedding.host),
                         ("static", "TEST_QDRANT", "ollama", OLLAMA_HOST))

    def test_version_follows_rag(self):
        plain = self.config().model_dump_json()
        first = self.config(OPENAI_RAG).model_dump_json()
        second = self.config({**OPENAI_RAG, "collection": "other"}).model_dump_json()
        self.assertEqual(len({plain, first, second}), 3)
        self.assertNotIn(SECRET, first)
        os.environ["QDRANT_URL"] = "http://127.0.0.1:1"
        self.assertEqual(self.config(OPENAI_RAG).model_dump_json(), first)

    def test_invalid_fields(self):
        cases = (
            ({**OPENAI_RAG, "mode": "x"}, "rag.mode"),
            ({**OPENAI_RAG, "collection": ""}, "rag.collection"),
            ({**OPENAI_RAG, "collection": 1}, "rag.collection"),
            ({**OPENAI_RAG, "url_env": "bad-name"}, "rag.url_env"),
            ({**OPENAI_RAG, "foo": SECRET}, "rag.foo"),
            ({"collection": "manual"}, "rag.embedding"),
            ({**OPENAI_RAG, "embedding": None}, "rag.embedding"),
            (with_embedding(provider="cohere"), "rag.embedding.provider"),
            (with_embedding(provider="dashscope"), "rag.embedding.provider"),
            (with_embedding(name=""), "rag.embedding.name"),
            (with_embedding(dimensions=0), "rag.embedding.dimensions"),
            (with_embedding(dimensions=-1), "rag.embedding.dimensions"),
            (with_embedding(dimensions="768"), "rag.embedding.dimensions"),
            (with_embedding(dimensions=True), "rag.embedding.dimensions"),
            (with_embedding(dimensions=1.5), "rag.embedding.dimensions"),
            (with_embedding(api_key_env="A-B"), "rag.embedding.api_key_env"),
            (with_embedding(api_key_env=""), "rag.embedding.api_key_env"),
            (with_embedding(base_url=1), "rag.embedding.base_url"),
            (with_embedding(host=1), "rag.embedding.host"),
            (with_embedding(parameters={"x": SECRET}), "rag.embedding.parameters"),
            (with_embedding(client_kwargs={"x": SECRET}), "rag.embedding.client_kwargs"),
            (with_embedding(pass_dimensions=False), "rag.embedding.pass_dimensions"),
        )
        for rag_config, field in cases:
            with self.subTest(field=field, rag=rag_config):
                with self.assertRaises(ValueError) as caught:
                    self.config(rag_config)
                self.assertEqual(str(caught.exception), f"Invalid configuration fields {field}")
                for value in ("cohere", "bad-name", SECRET, "768"):
                    self.assertNotIn(value, str(caught.exception))

    def test_unsupported_rag_type(self):
        for value in ("x", 1, [OPENAI_RAG]):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    self.config(value)
                self.assertEqual(str(caught.exception), "Invalid configuration fields rag")


class Rejected(Base):
    async def rejected(self, rag_config, *fields, plugins=None):
        with self.assertRaises(ConfigurationError) as caught:
            await assemble(self.config(rag_config, plugins), model=DeterministicModel())
        message = str(caught.exception)
        for field in fields:
            self.assertIn(field, message)
        for value in (OPENAI_HOST, OLLAMA_HOST, SECRET, QDRANT, "ftp://x", "127.0.0.1"):
            self.assertNotIn(value, message)
        return message

    async def test_provider_fields(self):
        await self.rejected(with_embedding(host=OLLAMA_HOST), "rag.embedding.host")
        await self.rejected({**OLLAMA_RAG, "embedding": {**OLLAMA_RAG["embedding"], "base_url": OPENAI_HOST}},
                            "rag.embedding.base_url")
        await self.rejected(with_embedding(base_url="ftp://x"), "rag.embedding.base_url")
        for value in ("", "HTTP://x", " http://x", "127.0.0.1:1"):
            with self.subTest(base_url=value):
                await self.rejected(with_embedding(base_url=value), "rag.embedding.base_url")

    async def test_missing_environment(self):
        os.environ["QDRANT_URL"] = ""
        self.assertEqual(await self.rejected(OPENAI_RAG), "缺少环境变量 QDRANT_URL")
        del os.environ["QDRANT_URL"]
        self.assertEqual(await self.rejected(OPENAI_RAG), "缺少环境变量 QDRANT_URL")
        os.environ["QDRANT_URL"] = QDRANT
        os.environ["OPENAI_API_KEY"] = ""
        self.assertEqual(await self.rejected(OPENAI_RAG), "缺少环境变量 OPENAI_API_KEY")
        os.environ["OPENAI_API_KEY"] = SECRET
        os.environ["TEST_EMBED_KEY"] = ""
        self.assertEqual(await self.rejected(with_embedding(api_key_env="TEST_EMBED_KEY")),
                         "缺少环境变量 TEST_EMBED_KEY")
        os.environ["TEST_QDRANT"] = ""
        self.assertEqual(await self.rejected({**OLLAMA_RAG}), "缺少环境变量 TEST_QDRANT")

    async def test_qdrant_address_prefix(self):
        for value in ("ftp://x", "127.0.0.1:6333", "HTTP://x", " http://x"):
            with self.subTest(value=value):
                os.environ["QDRANT_URL"] = value
                self.assertIn("rag.url_env", await self.rejected(OPENAI_RAG))

    async def test_explicit_key_variable_wins(self):
        os.environ["TEST_EMBED_KEY"] = "other-secret"
        agent = await assemble(self.config(with_embedding(api_key_env="TEST_EMBED_KEY")),
                               model=DeterministicModel())
        self.assertIs(type(agent), Agent)

    async def test_embedding_construction_failure_hidden(self):
        def fail(**kwargs):
            raise RuntimeError(f"{SECRET} {QDRANT}")

        with mock.patch("agentscope.embedding.OpenAIEmbeddingModel", fail):
            message = await self.rejected(OPENAI_RAG)
        self.assertEqual(message, "向量模型初始化失败，请检查 rag.embedding 配置")

    async def test_missing_extra(self):
        real = rag.importlib.import_module

        def missing(name):
            if name == "qdrant_client":
                raise ImportError(f"No module named {name} {SECRET}")
            return real(name)

        with mock.patch.object(rag.importlib, "import_module", missing):
            message = await self.rejected(OPENAI_RAG)
        self.assertEqual(message, "缺少 rag 依赖，请执行 uv sync --locked --extra rag")
        with mock.patch("agentbase.rag.build_middleware", side_effect=AssertionError):
            with mock.patch.object(rag.importlib, "import_module", missing):
                await self.rejected(OPENAI_RAG)

    async def test_import_error_on_first_operation(self):
        class Lazy:
            async def list_tools(self):
                raise ImportError(SECRET)

        with mock.patch("agentbase.rag.build_middleware", return_value=Lazy()):
            self.assertEqual(await self.rejected(OPENAI_RAG), "缺少 rag 依赖，请执行 uv sync --locked --extra rag")


class Recorder:
    """Stand-in for RAGMiddleware: records construction and tool listing."""

    def __init__(self, names=("search_knowledge",)):
        self.names = names
        self.built = []
        self.listed = 0

    def build(self, *args):
        self.built.append(args)
        return self

    async def list_tools(self):
        self.listed += 1
        return [FunctionTool(ping, name=name) for name in self.names]


class Assembly(Base):
    async def assemble(self, rag_config, plugins=None, recorder=None):
        recorder = recorder or Recorder()
        created = []

        def capture(**options):
            created.append(options)
            return SimpleNamespace(**options)

        with mock.patch("agentbase.rag.build_middleware", side_effect=recorder.build), \
                mock.patch("agentbase.factory.Agent", side_effect=capture):
            agent = await assemble(self.config(rag_config, plugins), model=DeterministicModel())
        return agent, created, recorder

    async def test_disabled_does_not_touch_rag(self):
        del os.environ["QDRANT_URL"]
        with mock.patch("agentbase.rag.agent_options", side_effect=AssertionError), \
                mock.patch("agentbase.rag.prepare", side_effect=AssertionError), \
                mock.patch("agentbase.rag.build_middleware", side_effect=AssertionError):
            agent = await assemble(self.config(), model=DeterministicModel())
        self.assertEqual((await agent.reply(user_message("hi"))).get_text_content(), "hello world")

    def test_disabled_never_imports_rag(self):
        code = (
            "import asyncio, sys\n"
            "from agentbase.cli import assemble\n"
            "from agentbase.config import load_config\n"
            "from tests.models import DeterministicModel\n"
            "asyncio.run(assemble(load_config(sys.argv[1]), model=DeterministicModel()))\n"
            "loaded = [n for n in ('agentbase.rag', 'agentscope.rag', 'qdrant_client') if n in sys.modules]\n"
            "print(loaded)\n"
        )
        env = {k: v for k, v in os.environ.items() if k != "QDRANT_URL"}
        result = subprocess.run([sys.executable, "-c", code, str(write_config(self.directory))],
                                env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "[]"), result.stderr)

    async def test_agentic(self):
        agent, created, recorder = await self.assemble(OPENAI_RAG)
        self.assertEqual(len(recorder.built), 1)
        url, collection, embedding, mode = recorder.built[0]
        self.assertEqual((url, collection, mode), (QDRANT, "manual", "agentic"))
        self.assertIs(type(embedding), OpenAIEmbeddingModel)
        self.assertEqual((embedding.model, embedding.dimensions), ("embed-small", 8))
        self.assertEqual(recorder.listed, 1)
        self.assertEqual(created[0]["middlewares"], [recorder])
        self.assertIsNotNone(await created[0]["toolkit"].get_tool("search_knowledge"))
        self.assertIs(agent.toolkit, created[0]["toolkit"])

    async def test_static(self):
        _, created, recorder = await self.assemble({**OPENAI_RAG, "mode": "static"})
        self.assertEqual([item[3] for item in recorder.built], ["static"])
        self.assertEqual(recorder.listed, 0)
        self.assertEqual(created[0]["middlewares"], [recorder])
        self.assertNotIn("toolkit", created[0])

    async def test_ollama_and_custom_address(self):
        os.environ["TEST_QDRANT"] = "https://qdrant.invalid:6333"
        os.environ.pop("OPENAI_API_KEY")
        _, _, recorder = await self.assemble(OLLAMA_RAG)
        url, _, embedding, mode = recorder.built[0]
        self.assertEqual((url, mode), ("https://qdrant.invalid:6333", "static"))
        self.assertIs(type(embedding), OllamaEmbeddingModel)
        self.assertEqual(embedding.credential.host, OLLAMA_HOST)

    async def test_ollama_ignores_key_variable(self):
        rag_config = {**OLLAMA_RAG, "embedding": {**OLLAMA_RAG["embedding"], "api_key_env": "MISSING_KEY"}}
        os.environ.pop("OPENAI_API_KEY")
        _, _, recorder = await self.assemble(rag_config)
        self.assertEqual(len(recorder.built), 1)

    async def test_openai_address_passthrough(self):
        _, _, recorder = await self.assemble(with_embedding(base_url=OPENAI_HOST))
        embedding = recorder.built[0][2]
        self.assertEqual(embedding.credential.base_url, OPENAI_HOST)
        self.assertEqual(embedding.credential.api_key.get_secret_value(), SECRET)

    async def test_ollama_default_host(self):
        rag_config = {**OLLAMA_RAG, "embedding": {k: v for k, v in OLLAMA_RAG["embedding"].items() if k != "host"}}
        _, _, recorder = await self.assemble(rag_config)
        self.assertIsNone(recorder.built[0][2].credential.host)

    async def test_plugin_order_and_tools_kept(self):
        plugins = [{"name": "local_time", "settings": {"timezone": "Asia/Shanghai"}},
                   {"name": "audit_log", "settings": {"output": str(Path(self.directory) / "audit.log")}}]
        _, created, recorder = await self.assemble(OPENAI_RAG, plugins)
        middlewares = created[0]["middlewares"]
        self.assertIs(middlewares[0], recorder)
        self.assertEqual(len(middlewares), 2)
        self.assertNotIn(recorder, middlewares[1:])
        toolkit = created[0]["toolkit"]
        for name in ("search_knowledge", "local_time"):
            self.assertIsNotNone(await toolkit.get_tool(name), name)

    async def test_tool_name_conflicts(self):
        plugins = [{"name": "local_time", "settings": {"timezone": "Asia/Shanghai"}}]
        with self.assertRaisesRegex(ValueError, "local_time"):
            await self.assemble(OPENAI_RAG, plugins, Recorder(("local_time",)))

    async def test_real_components(self):
        agent = await assemble(self.config(OPENAI_RAG), model=DeterministicModel())
        self.assertIs(type(agent), Agent)
        self.assertIsNotNone(await agent.toolkit.get_tool("search_knowledge"))
        static = await assemble(self.config({**OPENAI_RAG, "mode": "static"}), model=DeterministicModel())
        self.assertIsNone(await static.toolkit.get_tool("search_knowledge"))


class PerRequest(Base):
    """Per-request RAG switch: `use_rag` overrides the configured default (AB-12)."""

    async def post(self, rag_config, **extra):
        stub = AsyncMock(return_value={})
        store, model = Memory(), DeterministicModel()
        app = create_app(store, self.config(rag_config), model)
        with mock.patch("agentbase.rag.agent_options", stub):
            async with client(app) as c:
                response = await c.post(f"/api/sessions/{uuid4()}/reply",
                                        json=dict(request_id=str(uuid4()), text="hi", **extra))
        return response, stub, store

    def types(self, response):
        return [json.loads(line)["type"] for line in response.text.splitlines()]

    async def test_capability(self):
        for rag_config, expected in ((None, False), (OPENAI_RAG, True)):
            async with client(create_app(Memory(), self.config(rag_config), DeterministicModel())) as c:
                response = await c.get("/api/agent")
            self.assertEqual(response.json(), {"name": "support", "rag": expected})
            self.assertIs(response.json()["rag"], expected)

    async def test_false_skips_rag_even_when_configured(self):
        response, stub, _ = await self.post(OPENAI_RAG, use_rag=False)
        self.assertEqual((stub.await_count, self.types(response)[-1]), (0, "done"))

    async def test_true_enables_rag(self):
        response, stub, _ = await self.post(OPENAI_RAG, use_rag=True)
        self.assertEqual((stub.await_count, self.types(response)[-1]), (1, "done"))
        stub.assert_awaited_once_with(self.config(OPENAI_RAG).rag)

    async def test_omitted_or_null_follows_configuration(self):
        for extra in ({}, {"use_rag": None}):
            with self.subTest(extra=extra):
                response, stub, _ = await self.post(OPENAI_RAG, **extra)
                self.assertEqual((stub.await_count, self.types(response)[-1]), (1, "done"))
                response, stub, _ = await self.post(None, **extra)
                self.assertEqual((stub.await_count, self.types(response)[-1]), (0, "done"))

    async def test_true_without_configuration_is_rejected_before_stream(self):
        response, stub, store = await self.post(None, use_rag=True)
        self.assertEqual((response.status_code, response.json()), (400, {"detail": "未配置 RAG"}))
        self.assertEqual((stub.await_count, store.rows, store.turns), (0, [], 0))

    async def test_true_with_missing_environment_stays_in_stream(self):
        del os.environ["QDRANT_URL"]
        store, model = Memory(), DeterministicModel()
        app = create_app(store, self.config(OPENAI_RAG), model)
        async with client(app) as c:
            response = await c.post(f"/api/sessions/{uuid4()}/reply",
                                    json=dict(request_id=str(uuid4()), text="hi", use_rag=True))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.types(response), ["error"])
        self.assertNotIn("QDRANT", response.text)
        self.assertNotIn(SECRET, response.text)

    async def test_assemble_dispatch(self):
        configured, plain = self.config(OPENAI_RAG), self.config()
        for config, use_rag, calls in ((configured, None, 1), (configured, True, 1), (configured, False, 0),
                                       (plain, None, 0), (plain, False, 0)):
            with self.subTest(rag=config.rag is not None, use_rag=use_rag):
                stub = AsyncMock(return_value={})
                with mock.patch("agentbase.rag.agent_options", stub):
                    agent = await assemble(config, model=DeterministicModel(), use_rag=use_rag)
                self.assertEqual(stub.await_count, calls)
                self.assertIs(type(agent), Agent)

    async def test_assemble_true_without_configuration(self):
        stub = AsyncMock(return_value={})
        with mock.patch("agentbase.rag.agent_options", stub):
            with self.assertRaises(ConfigurationError) as caught:
                await assemble(self.config(), model=DeterministicModel(), use_rag=True)
        self.assertEqual((str(caught.exception), stub.await_count), ("未配置 RAG", 0))

    def test_false_never_imports_rag(self):
        # agentscope itself pulls in agentscope.embedding while building any Agent (also at baseline),
        # so "zero embedding" is pinned as: the module set equals that of a config without rag.
        code = (
            "import asyncio, sys\n"
            "from agentbase.cli import assemble\n"
            "from agentbase.config import load_config\n"
            "from tests.models import DeterministicModel\n"
            "asyncio.run(assemble(load_config(sys.argv[1]), model=DeterministicModel(), use_rag=False))\n"
            "names = ('agentbase.rag', 'agentscope.rag', 'qdrant_client')\n"
            "print([n for n in names if n in sys.modules], sorted(sys.modules))\n"
        )
        env = {k: v for k, v in os.environ.items() if k != "QDRANT_URL"}
        outputs = []
        for rag_config in (OPENAI_RAG, None):
            path = write_config(self.directory, rag_config, name=f"{rag_config is None}.yaml")
            result = subprocess.run([sys.executable, "-c", code, str(path)],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append(result.stdout.strip())
        self.assertTrue(outputs[0].startswith("[] "), outputs[0][:80])
        self.assertEqual(outputs[0], outputs[1])


class Store:
    def __init__(self):
        self.events = []
        self.documents = []

    def build(self, *args):
        self.events.append(("build", args))
        return self

    async def ensure_collection(self):
        self.events.append(("ensure",))

    async def insert_document(self, chunks):
        self.events.append(("insert",))
        self.documents.append(chunks)
        return "id"


class Ingest(Base):
    def setUp(self):
        super().setUp()
        self.docs = Path(self.directory) / "docs"
        self.docs.mkdir()
        (self.docs / "a.md").write_text("A\n\n" + "B" * 900, encoding="utf-8")
        (self.docs / "b.txt").write_text("C\n\nD", encoding="utf-8")
        (self.docs / "ignore.bin").write_text("ignored", encoding="utf-8")
        self.config_path = write_config(self.directory, {**OPENAI_RAG, "collection": "manual"})

    def run_main(self, *args, store=None):
        store = store or Store()
        output = io.StringIO()
        self.errors = io.StringIO()
        with mock.patch("sys.argv", ["agentbase", *map(str, args)]), \
                mock.patch("agentbase.rag.build_knowledge_base", side_effect=store.build), \
                redirect_stdout(output), redirect_stderr(self.errors):
            main()
        return output.getvalue(), store

    def test_directory(self):
        output, store = self.run_main("ingest", self.docs, "--config", self.config_path)
        self.assertEqual(output.strip().splitlines()[-1], "files=2 chunks=5 collection=manual")
        self.assertEqual([e[0] for e in store.events], ["build", "ensure", "insert", "insert"])
        _, collection, embedding = store.events[0][1]
        self.assertEqual(collection, "manual")
        self.assertIs(type(embedding), OpenAIEmbeddingModel)
        self.assertEqual(store.events[0][1][0], QDRANT)
        first, second = store.documents
        self.assertEqual([c.content.text for c in first], ["A", "B" * 800, "B" * 100])
        self.assertEqual([c.chunk_index for c in first], [0, 1, 2])
        self.assertEqual({c.total_chunks for c in first}, {3})
        self.assertEqual({c.source for c in first}, {"a.md"})
        self.assertEqual([c.content.text for c in second], ["C", "D"])
        self.assertEqual([c.chunk_index for c in second], [0, 1])
        self.assertEqual({c.total_chunks for c in second}, {2})
        self.assertEqual({c.source for c in second}, {"b.txt"})
        self.assertNotIn("ignored", str([c.content.text for chunks in store.documents for c in chunks]))

    def test_config_before_subcommand_and_file_source(self):
        output, store = self.run_main("--config", self.config_path, "ingest", self.docs / "b.txt")
        self.assertEqual(output.strip(), "files=1 chunks=2 collection=manual")
        self.assertEqual({c.source for c in store.documents[0]}, {"b.txt"})

    def test_nested_directory_order(self):
        nested = self.docs / "sub"
        nested.mkdir()
        (nested / "z.md").write_text("Z", encoding="utf-8")
        (self.docs / "sub.md").write_text("S", encoding="utf-8")
        _, store = self.run_main("ingest", self.docs, "--config", self.config_path)
        self.assertEqual([chunks[0].source for chunks in store.documents],
                         ["a.md", "b.txt", "sub.md", "sub/z.md"])

    def test_multiple_arguments_and_empty_files(self):
        (self.docs / "blank.md").write_text(" \n\n \r\n", encoding="utf-8")
        output, store = self.run_main("ingest", self.docs / "b.txt", self.docs / "blank.md",
                                      self.docs / "a.md", "--config", self.config_path)
        self.assertEqual(output.strip(), "files=2 chunks=5 collection=manual")
        self.assertEqual([chunks[0].source for chunks in store.documents], ["b.txt", "a.md"])

    def test_chunking(self):
        self.assertEqual(rag.split("  first line\r\nsecond\r\n\r\n\r\n  \r\nthird\n\n"),
                         ["first line\nsecond", "third"])
        self.assertEqual(rag.split("x" * 800), ["x" * 800])
        self.assertEqual([len(item) for item in rag.split("x" * 1601 + "\n\n" + "y")], [800, 800, 1, 1])
        self.assertEqual(rag.split(" \n\n"), [])

    def test_failures(self):
        for args, code in (((self.docs / "missing",), 1), ((self.docs / "ignore.bin",), 1)):
            with self.subTest(args=args):
                store = Store()
                with self.assertRaises(SystemExit) as caught:
                    self.run_main("ingest", *args, "--config", self.config_path, store=store)
                self.assertEqual(caught.exception.code, code)
                self.assertEqual([e[0] for e in store.events], ["build"])
                self.assertTrue(self.errors.getvalue().strip())
                self.assertNotIn("Traceback", self.errors.getvalue())

    def test_not_configured(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_main("ingest", self.docs, "--config", write_config(self.directory, name="plain.yaml"))
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("rag 配置", self.errors.getvalue())


class Process(Base):
    def run_cli(self, *args, env=None, code=CLI_CODE):
        full = dict(os.environ, **(env or {}))
        return subprocess.run([sys.executable, "-c", code, *map(str, args)], env=full, text=True,
                              capture_output=True, input="")

    def check_clean(self, result):
        output = result.stdout + result.stderr
        self.assertNotIn("Traceback", output)
        for value in (SECRET, QDRANT, "dummy", "127.0.0.1"):
            self.assertNotIn(value, output)

    def test_help(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("ingest", result.stdout)
        result = self.run_cli("ingest", "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("usage: agentbase ingest", result.stdout)
        self.assertIn("--config", result.stdout)

    def test_usage_errors(self):
        for args in (("ingest",), ("ingest", "--config"), ("unknown",)):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)

    def test_default_config_without_rag(self):
        result = self.run_cli("ingest", "README.md", "--config", "configs/agent.yaml")
        self.assertEqual(result.returncode, 2)
        self.assertIn("rag 配置", result.stderr)
        self.assertEqual(result.stdout, "")
        self.check_clean(result)
        result = self.run_cli("ingest", "README.md")
        self.assertEqual((result.returncode, "rag 配置" in result.stderr), (2, True))

    def test_missing_environment(self):
        path = write_config(self.directory, OPENAI_RAG)
        for name in ("QDRANT_URL", "OPENAI_API_KEY"):
            with self.subTest(name=name):
                result = self.run_cli("ingest", "README.md", "--config", path, env={name: ""})
                self.assertEqual(result.returncode, 2)
                self.assertIn(f"缺少环境变量 {name}", result.stderr)
                self.check_clean(result)

    def test_missing_path(self):
        path = write_config(self.directory, OPENAI_RAG)
        result = self.run_cli("ingest", Path(self.directory) / "missing", "--config", path)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())
        self.check_clean(result)
        self.assertNotIn("missing", result.stderr)

    def test_invalid_config_hidden(self):
        path = write_config(self.directory, with_embedding(dimensions=0))
        result = self.run_cli("ingest", "README.md", "--config", path)
        self.assertEqual(result.returncode, 1)
        self.check_clean(result)

    def test_missing_extra(self):
        path = write_config(self.directory, OPENAI_RAG)
        code = "import sys; sys.modules['qdrant_client'] = None; " + CLI_CODE
        for args in (("ingest", "README.md", "--config", path),):
            result = self.run_cli(*args, code=code)
            self.assertEqual(result.returncode, 2)
            self.assertIn("uv sync --locked --extra rag", result.stderr)
            self.check_clean(result)
        result = self.run_cli("--config", path, code=code)
        self.assertEqual(result.returncode, 2)
        self.assertIn("uv sync --locked --extra rag", result.stderr)
        self.check_clean(result)

    def test_chat_unchanged_without_rag(self):
        path = write_config(self.directory)
        result = self.run_cli("--config", path, env={"TEST_KEY": ""})
        self.assertEqual(result.returncode, 2)
        self.assertIn("缺少环境变量 TEST_KEY", result.stderr)
        result = self.run_cli("--config", path, env={"QDRANT_URL": ""})
        self.assertNotIn("QDRANT_URL", result.stderr)


if __name__ == "__main__":
    unittest.main()
