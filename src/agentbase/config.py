from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class ConfigurationError(ValueError):
    pass


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)


class AgentConfig(Settings):
    name: str = Field(min_length=1)
    system_prompt: str


class ModelConfig(Settings):
    provider: str = "openai"
    name: str = "gpt-4o-mini"
    api_key_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    base_url: str | None = None
    host: str | None = None
    client_kwargs: dict[str, Any] | None = None

    @field_validator("base_url")
    @classmethod
    def check_base_url(cls, value):
        if value is None:
            raise ValueError("base_url must be a string")
        return value

    @field_validator("client_kwargs", mode="before")
    @classmethod
    def check_client_kwargs(cls, value):
        if not isinstance(value, dict):
            raise ValueError("client_kwargs must be a mapping")
        if not all(isinstance(key, str) and key for key in value):
            raise ValueError("client_kwargs keys must be non-empty strings")
        return value


class PluginConfig(Settings):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    enabled: bool = True
    settings: dict[str, Any] = Field(default_factory=dict)


class EmbeddingConfig(Settings):
    provider: Literal["openai", "ollama"]
    name: str = Field(min_length=1)
    dimensions: int = Field(gt=0)
    api_key_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    base_url: str | None = None
    host: str | None = None


class RagConfig(Settings):
    collection: str = Field(min_length=1)
    mode: Literal["agentic", "static"] = "agentic"
    url_env: str = Field(default="QDRANT_URL", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    embedding: EmbeddingConfig


class Config(Settings):
    agent: AgentConfig
    model: ModelConfig = Field(default_factory=ModelConfig)
    plugins: list[PluginConfig] = Field(default_factory=list)
    # Omitted from the serialized config when unset, so the version of
    # configurations without RAG stays unchanged.
    rag: RagConfig | None = Field(default=None, exclude_if=lambda value: value is None)


def load_config(path: str | Path) -> Config:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return Config.model_validate(data)
    except yaml.YAMLError:
        raise ValueError("Invalid YAML configuration") from None
    except ValidationError as exc:
        fields = [".".join(map(str, err["loc"])) for err in exc.errors()]
        raise ValueError("Invalid configuration fields " + ", ".join(fields)) from None
