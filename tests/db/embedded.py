"""Run explicitly with python -m unittest tests.db.embedded, after npm ci in tests/db."""
import asyncio
import json
import re
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from agentbase.api import create_app
from agentbase.storage import Storage
from tests.models import DeterministicModel
from tests.test_api import client
from tests.test_storage import StorageChecks


class Rows:
    def __init__(self, rows):
        self.rows = rows

    async def fetchone(self):
        return next(iter(self.rows), None)

    async def fetchall(self):
        return self.rows


class Connection:
    """Only adapt placeholders and the small cursor surface used by Storage."""

    def __init__(self, process):
        self.process = process

    async def execute(self, sql, params=()):
        numbers = iter(range(1, len(params) + 1))
        sql = re.sub("%s", lambda _: f"${next(numbers)}", sql)
        payload = json.dumps(dict(sql=sql, values=params), default=str)
        self.process.stdin.write((payload + "\n").encode())
        await self.process.stdin.drain()
        line = await asyncio.wait_for(self.process.stdout.readline(), 15)
        if not line:
            raise RuntimeError("PGlite stopped unexpectedly")
        result = json.loads(line)
        if "error" in result:
            raise RuntimeError(result["code"], result["error"])
        return Rows(result["rows"])

    @asynccontextmanager
    async def transaction(self):
        await self.execute("BEGIN")
        try:
            yield
        except BaseException:
            await self.execute("ROLLBACK")
            raise
        else:
            await self.execute("COMMIT")


class Embedded(Storage):
    async def connect(self):
        return self.session()

    @asynccontextmanager
    async def session(self):
        db = Connection(self.url)
        try:
            yield db
        finally:
            await db.execute("SELECT pg_advisory_unlock_all()")


class Database(StorageChecks, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        process = await asyncio.create_subprocess_exec(
            "node", str(Path(__file__).with_name("engine.mjs")),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            limit=4 * 1024 * 1024,
        )
        self.addAsyncCleanup(self.shutdown, process)
        self.store = Embedded(process)
        self.sid = await self.store.create("test")

    async def shutdown(self, process):
        process.stdin.close()
        self.assertEqual(await asyncio.wait_for(process.wait(), 10), 0)

    async def test_constraints(self):
        async with self.store.turn(self.sid, uuid4(), "hello", "test") as (_, finish):
            await finish("world", "done")
        async with await self.store.connect() as db:
            for column, value, code in [
                ("seq", 1, "23505"), ("role", "user", "23505"),
                ("status", "invalid", "23514"), ("session_id", uuid4(), "23503")
            ]:
                with self.assertRaises(RuntimeError) as error:
                    await db.execute(f"UPDATE messages SET {column}=%s WHERE seq=2", (value,))
                self.assertEqual(error.exception.args[0], code)
            await db.execute("DELETE FROM sessions WHERE id=%s", (self.sid,))
        self.assertEqual(await self.store.history(self.sid), [])

    async def test_api_resume(self):
        async with client(create_app(self.store, model=DeterministicModel())) as c:
            sid = (await c.post("/api/sessions")).json()["id"]
            body = dict(request_id=str(uuid4()), text="第一轮 ' %s")
            path = f"/api/sessions/{sid}"
            result = await c.post(path + "/reply", json=body)
            self.assertEqual(json.loads(result.text.splitlines()[-1])["type"], "done")
        model = DeterministicModel()
        async with client(create_app(Embedded(self.store.url), model=model)) as c:
            duplicate = await c.post(path + "/reply", json=body)
            self.assertEqual(duplicate.json()["type"], "error")
            self.assertFalse(model.inputs)
            await c.post(path + "/reply", json=dict(request_id=str(uuid4()), text="继续"))
            self.assertIn(body["text"], str(model.inputs[0]))
            history = (await c.get(path + "/messages")).json()
            self.assertEqual([m["seq"] for m in history], [1, 2, 3, 4])
            self.assertEqual((await c.get("/api/sessions")).json()[0]["title"], body["text"])

    async def test_snapshot_failure_rolls_back_message(self):
        # Deliberately reject the second statement of finish() in this disposable DB.
        async with await self.store.connect() as db:
            await db.execute("ALTER TABLE sessions ADD CHECK (snapshot IS NULL)")
        async with client(create_app(self.store, model=DeterministicModel())) as c:
            sid = (await c.post("/api/sessions")).json()["id"]
            result = await c.post(f"/api/sessions/{sid}/reply",
                                  json=dict(request_id=str(uuid4()), text="hello"))
            events = [json.loads(line)["type"] for line in result.text.splitlines()]
            self.assertEqual(events, ["delta", "delta", "error"])
        async with await self.store.connect() as db:
            row = await (await db.execute(
                "SELECT status, content FROM messages WHERE session_id=%s AND seq=2", (sid,)
            )).fetchone()
            self.assertEqual(row, {"status": "pending", "content": ""})
        self.assertEqual((await self.store.history(sid))[-1]["status"], "interrupted")
