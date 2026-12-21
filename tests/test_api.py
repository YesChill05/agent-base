import asyncio
import json
import os
import unittest
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import psycopg
from agentscope.state import AgentState

from agentbase.api import create_app, generate, Prompt
from agentbase.config import load_config
from agentbase.storage import Storage
from tests.models import DeterministicModel


class Memory:
    def __init__(self):
        self.rows = []
        self.fail = False
        self.turns = 0

    @asynccontextmanager
    async def turn(self, sid, rid, text, version):
        self.turns += 1
        async def finish(content, status):
            if self.fail:
                raise psycopg.OperationalError("secret")
            self.rows.append((content, status))
            return str(uuid4())
        yield AgentState(), finish

    async def sessions(self):
        raise psycopg.OperationalError("secret")


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


class API(unittest.IsolatedAsyncioTestCase):
    async def test_agent_capability(self):
        async with client(create_app(Memory(), model=DeterministicModel())) as c:
            r = await c.get("/api/agent")
        self.assertEqual((r.status_code, r.json()), (200, {"name": "support", "rag": False}))
        self.assertIs(r.json()["rag"], False)

    async def test_use_rag_unconfigured(self):
        store, model = Memory(), DeterministicModel()
        async with client(create_app(store, model=model)) as c:
            sid = uuid4()
            r = await c.post(f"/api/sessions/{sid}/reply",
                             json=dict(request_id=str(uuid4()), text="hi", use_rag=True))
            self.assertEqual((r.status_code, r.json()), (400, {"detail": "未配置 RAG"}))
            self.assertNotIn("application/x-ndjson", r.headers["content-type"])
            self.assertEqual((store.rows, store.turns, model.inputs), ([], 0, []))
            for extra in ({"use_rag": False}, {"use_rag": None}, {}):
                r = await c.post(f"/api/sessions/{sid}/reply",
                                 json=dict(request_id=str(uuid4()), text="hi", **extra))
                self.assertEqual(r.status_code, 200, extra)
                self.assertEqual([json.loads(line)["type"] for line in r.text.splitlines()],
                                 ["delta", "delta", "done"])
            self.assertEqual((len(store.rows), store.turns), (3, 3))

    async def test_use_rag_must_be_boolean(self):
        store, model = Memory(), DeterministicModel()
        async with client(create_app(store, model=model)) as c:
            for value in ("yes", 1, 0, {}, [], "true"):
                r = await c.post(f"/api/sessions/{uuid4()}/reply",
                                 json=dict(request_id=str(uuid4()), text="hi", use_rag=value))
                self.assertEqual(r.status_code, 422, value)
        self.assertEqual((store.rows, store.turns, model.inputs), ([], 0, []))

    async def test_commit(self):
        store = Memory()
        async with client(create_app(store, model=DeterministicModel())) as c:
            for failure in (False, True):
                store.fail = failure
                r = await c.post(f"/api/sessions/{uuid4()}/reply",
                                 json=dict(request_id=str(uuid4()), text="hi"))
                events = [json.loads(line) for line in r.text.splitlines()]
                self.assertEqual([e["type"] for e in events],
                                 ["delta","delta","error" if failure else "done"])
                self.assertNotIn("secret", r.text)
            self.assertEqual((await c.get("/api/sessions")).status_code, 503)

    async def test_disconnect_and_stop(self):
        store = Memory()
        config = load_config("configs/agent.yaml")
        runs = {}
        for disconnect in (False, True):
            sid = uuid4()
            stream = generate(store, config, "test", runs, sid,
                              Prompt(request_id=uuid4(), text="hi"), DeterministicModel(delay=.02))
            self.assertIn("hello", await anext(stream))
            if disconnect:
                await stream.aclose()
            else:
                pending = asyncio.create_task(anext(stream))
                await asyncio.sleep(.001)
                runs[sid].stop()
                self.assertIn("interrupted", await pending)
                await stream.aclose()
            self.assertFalse(runs)
            self.assertEqual(store.rows[-1], ("hello", "interrupted"))

    @unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL")
    async def test_postgres_api(self):
        from pathlib import Path
        db = Storage(os.environ["TEST_DATABASE_URL"])
        async with await db.connect() as conn:
            await conn.execute(Path("db/001_init.sql").read_text())
        model = DeterministicModel(delay=.05)
        ids = []
        try:
            async with client(create_app(db, model=model)) as c:
                for _ in range(2):
                    ids.append((await c.post("/api/sessions")).json()["id"])
                body = dict(request_id=str(uuid4()),text="first")
                results = await asyncio.gather(*[
                    c.post(f"/api/sessions/{sid}/reply", json=body) for sid in ids + ids[:1]])
                self.assertEqual(sum('"done"' in r.text for r in results), 2)
                self.assertEqual(len(model.inputs), 2)
            async with client(create_app(Storage(db.url), model=model)) as c:
                await c.post(f"/api/sessions/{ids[0]}/reply",
                             json=dict(request_id=str(uuid4()),text="next"))
                self.assertIn("first", str(model.inputs[-1]))
        finally:
            async with await db.connect() as conn:
                for sid in ids:
                    await conn.execute("DELETE FROM sessions WHERE id=%s", (sid,))

class StreamLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_send_failure(self):
        from agentbase.api import ReplyStream
        store, runs = Memory(), {}
        body = generate(store, load_config("configs/agent.yaml"), "test", runs, uuid4(),
                        Prompt(request_id=uuid4(), text="hello"), DeterministicModel())

        async def disconnected(event):
            if event["type"] == "http.response.body":
                raise OSError("closed")

        with self.assertRaises(OSError):
            await ReplyStream(body).stream_response(disconnected)
        self.assertEqual(store.rows, [("hello", "interrupted")])
        self.assertFalse(runs)

    async def test_delayed_markdown(self):
        from tests.browser_api import Delayed, gate
        gate.clear()
        store, runs = Memory(), {}
        stream = generate(store, load_config("configs/agent.yaml"), "test", runs, uuid4(),
                          Prompt(request_id=uuid4(), text="hello"),
                          Delayed(chunks=("- 标题\n\n```py\n", "42\n```")))
        first = json.loads(await asyncio.wait_for(anext(stream), 1))
        self.assertEqual(first["text"], "- 标题\n\n```py\n")
        gate.set()
        rest = [json.loads(e) async for e in stream]
        self.assertEqual([e["type"] for e in rest], ["delta","done"])
        self.assertEqual(store.rows, [(first["text"]+"42\n```","done")])
