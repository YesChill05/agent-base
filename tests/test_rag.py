import os
import unittest
from uuid import uuid4

from agentscope.agent import Agent
from agentscope.credential import OpenAICredential
from agentscope.embedding import EmbeddingModelBase, EmbeddingResponse
from agentscope.message import Msg, TextBlock, ToolCallBlock
from agentscope.rag import Chunk, KnowledgeBase, QdrantStore
from agentscope.state import AgentState
from agentscope.tool import Toolkit

from examples.native_rag import middleware, native_rag
from tests.models import DeterministicModel


class Vector(EmbeddingModelBase):
    def __init__(self):
        super().__init__(OpenAICredential(api_key="offline"), "test", 2, None, 512, 16, 0, 0)

    async def __call__(self, inputs, **kwargs):
        return EmbeddingResponse(embeddings=[[1., 0.] for _ in inputs])


class Retrieval(unittest.IsolatedAsyncioTestCase):
    async def test_local(self):
        await self.exercise(None)

    @unittest.skipUnless(os.getenv("TEST_QDRANT_URL"), "TEST_QDRANT_URL")
    async def test_remote(self):
        await self.exercise(os.environ["TEST_QDRANT_URL"])

    async def exercise(self, url):
        store = QdrantStore(url=url) if url else QdrantStore(location=":memory:")
        name = "test_" + uuid4().hex
        token = uuid4().hex
        vector = Vector()
        kb = KnowledgeBase(name, "手册", vector, store, name)
        await kb.ensure_collection()
        try:
            await kb.insert_document([Chunk(content=TextBlock(text=token), source="manual",
                                            chunk_index=0, total_chunks=1)])
            def plugin(mode):
                if url:
                    return native_rag(url, name, vector, mode)
                return middleware(store, name, vector, mode)

            model = DeterministicModel()
            agent = Agent("demo", "help", model, middlewares=[plugin("static")])
            await agent.reply(Msg(name="user", content=[TextBlock(text="手册")], role="user"))
            self.assertIn(token, str(model.inputs[0]))
            tools = Toolkit()
            for tool in await plugin("agentic").list_tools():
                await tools.add_tool(tool)
            call = ToolCallBlock(id="search", name="search_knowledge", input='{"query":"手册"}')
            results = [r async for r in tools.call_tool(call, AgentState())]
            self.assertIn(token, str(results))
        finally:
            await store.delete_collection(name)
