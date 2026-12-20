import os
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
from agentscope.state import AgentState
from psycopg.rows import dict_row


class Conflict(Exception):
    pass


class Storage:
    def __init__(self, url=None):
        self.url = url or os.getenv("DATABASE_URL")

    async def connect(self):
        if not self.url:
            raise psycopg.OperationalError("DATABASE_URL")
        return await psycopg.AsyncConnection.connect(
            self.url, autocommit=True, row_factory=dict_row, connect_timeout=5
        )

    async def create(self, version):
        sid = uuid4()
        async with await self.connect() as db:
            await db.execute("INSERT INTO sessions(id, config_version) VALUES (%s,%s)", (sid, version))
        return sid

    async def sessions(self):
        async with await self.connect() as db:
            return await (await db.execute("""
                SELECT s.id, s.updated_at, COALESCE(left(m.content,48),'新对话') AS title
                FROM sessions s LEFT JOIN messages m ON m.session_id=s.id AND m.seq=1
                ORDER BY s.updated_at DESC, s.id
            """)).fetchall()

    async def history(self, sid):
        async with await self.connect() as db, db.transaction():
            # Only recover a stale turn when no worker holds its session lock.
            lock = await db.execute(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS held", (str(sid),)
            )
            if (await lock.fetchone())["held"]:
                await db.execute("""
                    UPDATE messages SET status='interrupted'
                    WHERE session_id=%s AND status='pending'
                """, (sid,))
            return await (await db.execute("""
                SELECT id, role, content, status, request_id, seq FROM messages
                WHERE session_id=%s ORDER BY seq
            """, (sid,))).fetchall()

    @asynccontextmanager
    async def turn(self, sid, rid, text, version):
        # The session lock lasts until connection close, including model generation.
        async with await self.connect() as db:
            await db.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))", (str(sid),))
            async with db.transaction():
                row = await (await db.execute(
                    "SELECT snapshot, config_version FROM sessions WHERE id=%s", (sid,)
                )).fetchone()
                if not row or row["config_version"] != version:
                    raise Conflict("会话不存在或配置已更改，请新建对话")
                previous = await db.execute(
                    "SELECT 1 FROM messages WHERE session_id=%s AND request_id=%s", (sid, rid)
                )
                if await previous.fetchone():
                    raise Conflict("重复请求，请刷新对话")
                state = (AgentState.model_validate(row["snapshot"]) if row["snapshot"]
                         else AgentState(session_id=str(sid)))
                await db.execute("""
                    UPDATE messages SET status='interrupted'
                    WHERE session_id=%s AND status='pending'
                """, (sid,))
                seq = (await (await db.execute(
                    "SELECT COALESCE(max(seq),0) AS n FROM messages WHERE session_id=%s", (sid,)
                )).fetchone())["n"]
                mid = uuid4()
                await db.execute("""
                    INSERT INTO messages(id,session_id,seq,role,content,status,request_id)
                    VALUES (%s,%s,%s,'user',%s,'done',%s),(%s,%s,%s,'assistant','','pending',%s)
                """, (uuid4(),sid,seq+1,text,rid,mid,sid,seq+2,rid))

            async def finish(content, status):
                async with db.transaction():
                    await db.execute("UPDATE messages SET content=%s,status=%s WHERE id=%s",
                                     (content,status,mid))
                    await db.execute("""
                        UPDATE sessions SET updated_at=clock_timestamp(),
                        snapshot=COALESCE(%s::jsonb,snapshot) WHERE id=%s
                    """, (state.model_dump_json() if status == "done" else None, sid))
                return str(mid)

            yield state, finish
