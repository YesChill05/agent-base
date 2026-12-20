import os
import subprocess
import sys
import unittest
from pathlib import Path
from uuid import uuid4

from agentscope.message import Msg, ToolCallBlock
from agentscope.state import AgentState

from agentbase.storage import Conflict, Storage


class State(unittest.TestCase):
    def test_roundtrip(self):
        state = AgentState(context=[Msg(name="demo", role="assistant", content=[
            ToolCallBlock(name="local_time", id="clock", input="{}")
        ])])
        process = subprocess.run([sys.executable, "-c",
            "import sys; from agentscope.state import AgentState; "
            "print(AgentState.model_validate_json(sys.stdin.read()).model_dump_json())"],
            input=state.model_dump_json(), text=True, capture_output=True, check=True)
        self.assertEqual(AgentState.model_validate_json(process.stdout), state)


class StorageChecks:
    async def test_resume(self):
        rid = uuid4()
        async with self.store.turn(self.sid, rid, "first", "test") as (state, finish):
            state.summary = "persist"
            await finish("text", "done")
        fresh = type(self.store)(self.store.url)
        with self.assertRaises(Conflict):
            async with fresh.turn(self.sid, rid, "again", "test"):
                self.fail()
        async with fresh.turn(self.sid, uuid4(), "next", "test") as (state, finish):
            self.assertEqual(state.summary, "persist")
            await finish("", "interrupted")
        history = await self.store.history(self.sid)
        self.assertEqual([m["seq"] for m in history], [1,2,3,4])
        self.assertEqual(history[-1]["status"], "interrupted")


    async def test_recovery(self):
        async with self.store.turn(self.sid, uuid4(), "first", "test") as (state, finish):
            state.summary = "committed"
            await finish("answer", "done")
        async with self.store.turn(self.sid, uuid4(), "second", "test") as (state, finish):
            state.summary = "partial"
            await finish("fragment", "interrupted")
        async with self.store.turn(self.sid, uuid4(), "third", "test"):
            pass  # Simulate a worker disappearing after committing the pending row.
        rows = await self.store.history(self.sid)
        self.assertEqual([m["status"] for m in rows[1::2]], ["done", "interrupted", "interrupted"])
        self.assertEqual(rows[3]["content"], "fragment")
        with self.assertRaises(Conflict):
            async with self.store.turn(self.sid, uuid4(), "stale", "changed"):
                self.fail()
        async with self.store.turn(self.sid, uuid4(), "last", "test") as (state, finish):
            self.assertEqual(state.summary, "committed")
            await finish("ok", "done")
        self.assertEqual(len(await self.store.history(self.sid)), 8)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL")
class Postgres(StorageChecks, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Storage(os.environ["TEST_DATABASE_URL"])
        async with await self.store.connect() as db:
            await db.execute(Path("db/001_init.sql").read_text())
        self.sid = await self.store.create("test")

    async def asyncTearDown(self):
        async with await self.store.connect() as db:
            await db.execute("DELETE FROM sessions WHERE id=%s", (self.sid,))

    async def test_active_session_lock(self):
        async with self.store.turn(self.sid, uuid4(), "first", "test") as (_, finish):
            rows = await self.store.history(self.sid)
            self.assertEqual(rows[-1]["status"], "pending")
            await finish("done", "done")
        self.assertEqual((await self.store.history(self.sid))[-1]["status"], "done")
