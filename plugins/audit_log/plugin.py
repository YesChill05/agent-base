from pathlib import Path
from time import perf_counter
from typing import Literal

from agentscope.event import ReplyEndEvent
from agentscope.middleware import MiddlewareBase
from pydantic import BaseModel, ConfigDict


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    output: Path = Path("logs/audit.log")
    level: Literal["INFO", "ERROR"] = "INFO"


class AuditLog(MiddlewareBase):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings

    async def on_reply(self, agent, input_kwargs, next_handler):
        start = perf_counter()
        status = "error"
        try:
            async for event in next_handler(**input_kwargs):
                if isinstance(event, ReplyEndEvent):
                    status = getattr(event.finished_reason, "value", event.finished_reason)
                yield event
        finally:
            elapsed = perf_counter() - start
            if self.settings.level == "INFO" or status != "completed":
                path = self.settings.output
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as log:
                    log.write(f"duration_ms={elapsed * 1000:.3f} status={status}\n")


def build(settings: Settings) -> MiddlewareBase:
    return AuditLog(settings)
