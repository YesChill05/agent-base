from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agentscope.message import TextBlock
from agentscope.tool import FunctionTool, ToolChunk
from pydantic import BaseModel, ConfigDict, field_validator


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Invalid timezone") from None
        return value


def build(settings: Settings) -> FunctionTool:
    zone = ZoneInfo(settings.timezone)

    def local_time() -> ToolChunk:
        """Return the current time in the configured time zone."""
        now = datetime.now(UTC).astimezone(zone)
        return ToolChunk(content=[TextBlock(text=now.isoformat(timespec="seconds"))])

    return FunctionTool(local_time, is_read_only=True)
