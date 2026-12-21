import argparse
import asyncio
import os

from agentscope.credential import (
    AnthropicCredential, DashScopeCredential, DeepSeekCredential, GeminiCredential,
    MiniMaxCredential, MoonshotCredential, OllamaCredential, OpenAICredential,
    VolcengineCredential, XAICredential, ZhipuCredential,
)
from agentscope.message import Msg, TextBlock
from agentscope.model import (
    AnthropicChatModel, DashScopeChatModel, DeepSeekChatModel, GeminiChatModel,
    MiniMaxChatModel, MoonshotChatModel, OllamaChatModel, OpenAIChatModel,
    OpenAIResponseModel, VolcengineChatModel, XAIChatModel, ZhipuChatModel,
)

from .config import ConfigurationError, load_config
from .factory import create_agent_async

PROVIDERS = {
    "openai": (OpenAICredential, OpenAIChatModel),
    "openai_responses": (OpenAICredential, OpenAIResponseModel),
    "deepseek": (DeepSeekCredential, DeepSeekChatModel),
    "anthropic": (AnthropicCredential, AnthropicChatModel),
    "gemini": (GeminiCredential, GeminiChatModel),
    "dashscope": (DashScopeCredential, DashScopeChatModel),
    "moonshot": (MoonshotCredential, MoonshotChatModel),
    "minimax": (MiniMaxCredential, MiniMaxChatModel),
    "zhipu": (ZhipuCredential, ZhipuChatModel),
    "volcengine": (VolcengineCredential, VolcengineChatModel),
    "xai": (XAICredential, XAIChatModel),
    "ollama": (OllamaCredential, OllamaChatModel),
}
KEY_ENVS = {
    "openai": "OPENAI_API_KEY",
    "openai_responses": "OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "dashscope": "DASHSCOPE_API_KEY",
    "moonshot": "MOONSHOT_API_KEY",
    "minimax": "MINIMAX_API_KEY",
    "zhipu": "ZHIPU_API_KEY",
    "volcengine": "VOLCENGINE_API_KEY",
    "xai": "XAI_API_KEY",
}
NO_BASE_URL = {"gemini", "xai", "ollama"}
RESERVED_CLIENT_KWARGS = ("api_key", "base_url", "host", "organization")


def user_message(text):
    return Msg(name="user", role="user", content=[TextBlock(text=text)])


def check_fields(settings):
    if settings.base_url is not None:
        if settings.provider in NO_BASE_URL:
            raise ConfigurationError("model.base_url 不适用于当前供应商")
        if not settings.base_url.startswith(("http://", "https://")):
            raise ConfigurationError("model.base_url 必须以 http:// 或 https:// 开头")
    if settings.host is not None and settings.provider != "ollama":
        raise ConfigurationError("model.host 仅支持 provider 为 ollama")
    reserved = [key for key in RESERVED_CLIENT_KWARGS if key in (settings.client_kwargs or {})]
    if reserved:
        raise ConfigurationError("model.client_kwargs 不得包含保留键 " + "、".join(reserved))


def credential_options(settings):
    options = {}
    if settings.base_url is not None:
        options["base_url"] = settings.base_url
    if settings.host is not None:
        options["host"] = settings.host
    if settings.provider != "ollama":
        name = settings.api_key_env or KEY_ENVS[settings.provider]
        key = os.getenv(name)
        if not key:
            raise ConfigurationError(f"缺少环境变量 {name}")
        options["api_key"] = key
    return options


async def assemble(config, state=None, model=None, use_rag=None):
    enabled = config.rag is not None if use_rag is None else use_rag
    if enabled and config.rag is None:
        raise ConfigurationError("未配置 RAG")
    settings = config.model
    if settings.provider not in PROVIDERS:
        raise ConfigurationError("不支持的供应商，请检查 model.provider")
    check_fields(settings)
    if model is None:
        options = credential_options(settings)
        credential, provider = PROVIDERS[settings.provider]
        try:
            model = provider(credential=credential(**options), model=settings.name,
                             client_kwargs=settings.client_kwargs)
        except Exception:
            raise ConfigurationError("模型客户端初始化失败，请检查 model 配置") from None
    options = {}
    if enabled:
        from . import rag
        options = await rag.agent_options(config.rag)
    return await create_agent_async(**config.agent.model_dump(), model=model,
                                    state=state, plugins=config.plugins, **options)


async def chat(path):
    agent = await assemble(load_config(path))
    while True:
        try:
            text = input("你 › ").strip()
        except EOFError:
            return
        if text == "/exit":
            return
        if text:
            reply = await agent.reply(user_message(text))
            print(f"{agent.name} › {reply.get_text_content()}")


async def ingest(path, inputs):
    config = load_config(path)
    if config.rag is None:
        raise ConfigurationError("缺少 rag 配置，请先在配置文件中添加 rag 段")
    from . import rag
    files, chunks = await rag.ingest(config.rag, inputs)
    print(f"files={files} chunks={chunks} collection={config.rag.collection}")


def main():
    parser = argparse.ArgumentParser(prog="agentbase")
    parser.add_argument("--config", default="configs/agent.yaml")
    commands = parser.add_subparsers(dest="command")
    command = commands.add_parser("ingest", help="把 .md/.txt 文档写入 rag 配置指定的知识库集合")
    command.add_argument("paths", nargs="+", metavar="PATH", help="文件或目录（目录递归收集 .md/.txt）")
    command.add_argument("--config", default=argparse.SUPPRESS)
    args = parser.parse_args()
    ingesting = args.command == "ingest"
    try:
        asyncio.run(ingest(args.config, args.paths) if ingesting else chat(args.config))
    except ConfigurationError as exc:
        parser.exit(2, f"{exc}\n")
    except KeyboardInterrupt:
        return
    except Exception:
        parser.exit(1, "入库失败，请检查配置、路径、向量服务与向量模型。\n" if ingesting
                    else "启动或对话失败，请检查配置、网络与模型凭据。\n")
