import asyncio
import hashlib
import json
import os
from contextlib import aclosing
from uuid import UUID

import anyio
import psycopg
from agentscope.event import ReplyEndEvent, TextBlockDeltaEvent, TextBlockStartEvent
from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, StrictBool, StringConstraints
from typing import Annotated

from .cli import assemble, user_message
from .config import load_config
from .storage import Conflict, Storage


class Prompt(BaseModel):
    request_id: UUID
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64000)]
    use_rag: StrictBool | None = None


def frame(kind, **fields):
    return json.dumps(dict(type=kind, **fields), ensure_ascii=False) + "\n"


class ReplyStream(StreamingResponse):
    async def stream_response(self, send):
        try:
            await super().stream_response(send)
        finally:
            # The socket may close while the generator is suspended at yield.
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()


class Run:
    def __init__(self, rid):
        self.rid = rid
        self.stopped = False
        self.pending = None

    def stop(self):
        self.stopped = True
        if self.pending:
            self.pending.cancel()

    async def events(self, agent, text):
        async with aclosing(agent.reply_stream(user_message(text))) as stream:
            while not self.stopped:
                self.pending = asyncio.create_task(anext(stream))
                try:
                    event = await self.pending
                except StopAsyncIteration:
                    break
                except asyncio.CancelledError:
                    if not self.stopped:
                        raise
                    break
                finally:
                    self.pending = None
                yield event


async def generate(storage, config, version, runs, sid, prompt, model):
    try:
        async with storage.turn(sid, prompt.request_id, prompt.text, version) as (state, finish):
            run = runs[sid] = Run(prompt.request_id)
            parts = []
            status = "error"
            agent = None
            try:
                agent = await assemble(config, state, model, prompt.use_rag)
                async with aclosing(run.events(agent, prompt.text)) as events:
                    async for event in events:
                        if isinstance(event, TextBlockStartEvent):
                            if parts and not event.continues_text:
                                parts.append("\n")
                                yield frame("delta", text="\n")
                        elif isinstance(event, TextBlockDeltaEvent):
                            parts.append(event.delta)
                            yield frame("delta", text=event.delta)
                        elif isinstance(event, ReplyEndEvent):
                            status = str(event.finished_reason)
                if status not in ("done", "completed", "interrupted"):
                    status = "error"
                elif status == "completed":
                    status = "done"
            except (asyncio.CancelledError, GeneratorExit):
                run.stop()
                raise
            except Exception:
                status = "error"
            finally:
                runs.pop(sid, None)
                with anyio.CancelScope(shield=True):
                    if run.stopped and status != "interrupted":
                        status = "interrupted"
                        if agent and state.reply_id:
                            list(agent.interrupt_reply(state, agent.name))
                    mid = await finish("".join(parts), status)
        if status == "done":
            yield frame("done", messageId=mid)
        elif status == "interrupted":
            yield frame("interrupted")
        else:
            yield frame("error", message="回复失败，请检查模型配置后重试")
    except Conflict as exc:
        yield frame("error", message=str(exc))
    except Exception:
        yield frame("error", message="会话读写失败，请刷新后重试")


def create_app(storage=None, config=None, model=None):
    app = FastAPI(title="agent基座")
    config = config or load_config(os.getenv("AGENT_CONFIG", "configs/agent.yaml"))
    version = hashlib.sha256(config.model_dump_json().encode()).hexdigest()
    storage = storage or Storage()
    runs = {}

    @app.exception_handler(psycopg.Error)
    async def unavailable(request, exc):
        return JSONResponse({"detail": "数据库不可用"}, status_code=503)

    @app.get("/api/agent")
    async def agent_info():
        return {"name": config.agent.name, "rag": config.rag is not None}

    @app.post("/api/sessions")
    async def create():
        return {"id": await storage.create(version)}

    @app.get("/api/sessions")
    async def sessions():
        return await storage.sessions()

    @app.get("/api/sessions/{sid}/messages")
    async def history(sid: UUID):
        return await storage.history(sid)

    @app.post("/api/sessions/{sid}/reply")
    async def reply(sid: UUID, prompt: Prompt):
        if prompt.use_rag is True and config.rag is None:
            return JSONResponse({"detail": "未配置 RAG"}, status_code=400)
        return ReplyStream(generate(storage, config, version, runs, sid, prompt, model),
                                 media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/sessions/{sid}/interrupt")
    async def interrupt(sid: UUID, request_id: UUID | None = None):
        run = runs.get(sid)
        if run and (request_id is None or request_id == run.rid):
            run.stop()
            return {"interrupted": True}
        return {"interrupted": False}

    return app


app = create_app()
