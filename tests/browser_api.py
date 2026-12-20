"""Loopback-only Playwright fixture, no real provider or database."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from agentscope.state import AgentState
from fastapi import Response

from agentbase.api import create_app
from agentbase.config import load_config
from tests.models import DeterministicModel

gate = asyncio.Event()


class Delayed(DeterministicModel):
    async def __call__(self, *args, **kwargs):
        stream = await super().__call__(*args, **kwargs)

        async def chunks():
            async for chunk in stream:
                yield chunk
                await gate.wait()
        return chunks()


class Store:
    def __init__(self):
        self.data = {}

    async def create(self, version):
        sid = uuid4()
        self.data[sid] = []
        gate.clear()
        return sid

    async def sessions(self):
        return [dict(id=sid, updated_at=datetime.now(timezone.utc),
                     title=rows[0]["content"] if rows else "新对话")
                for sid, rows in reversed(self.data.items())]

    async def history(self, sid):
        return self.data[sid]

    @asynccontextmanager
    async def turn(self, sid, rid, text, version):
        self.data[sid].append(dict(id=uuid4(), role="user", request_id=rid,
                                   content=text, status="done"))

        async def finish(content, status):
            mid = uuid4()
            self.data[sid].append(dict(id=mid, role="assistant", request_id=rid,
                                       content=content, status=status))
            return str(mid)

        yield AgentState(), finish


config = load_config("configs/agent.yaml")
config.plugins.clear()
app = create_app(Store(), config, Delayed(chunks=(
    "- 第一段\n" + "- 测试内容\n" * 60 + "\n```python\nprint(",
    "42)\n```\n\n第二段",
)))


@app.post("/api/release")
async def release():
    gate.set()
    return Response(status_code=204)
