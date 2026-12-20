import argparse
import asyncio
import os

from agentscope.credential import DeepSeekCredential, OpenAICredential
from agentscope.message import Msg, TextBlock
from agentscope.model import DeepSeekChatModel, OpenAIChatModel

from .config import load_config
from .factory import create_agent_async

PROVIDERS = {
    "openai": (OpenAICredential, OpenAIChatModel),
    "deepseek": (DeepSeekCredential, DeepSeekChatModel),
}


class ConfigurationError(ValueError):
    pass


def user_message(text):
    return Msg(name="user", role="user", content=[TextBlock(text=text)])


async def assemble(config, state=None, model=None):
    settings = config.model
    if settings.base_url is not None and settings.provider != "openai":
        raise ConfigurationError("model.base_url 仅支持 provider 为 openai")
    if model is None:
        if settings.provider not in PROVIDERS:
            raise ConfigurationError("不支持的供应商，请检查 model.provider")
        key = os.getenv(settings.api_key_env)
        if not key:
            raise ConfigurationError(f"缺少环境变量 {settings.api_key_env}")
        credential, provider = PROVIDERS[settings.provider]
        options = {"base_url": settings.base_url} if settings.provider == "openai" else {}
        try:
            model = provider(credential=credential(api_key=key, **options), model=settings.name)
        except Exception:
            raise ConfigurationError("模型客户端初始化失败，请检查 model 配置") from None
    return await create_agent_async(**config.agent.model_dump(), model=model,
                                    state=state, plugins=config.plugins)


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


def main():
    parser = argparse.ArgumentParser(prog="agentbase")
    parser.add_argument("--config", default="configs/agent.yaml")
    try:
        asyncio.run(chat(parser.parse_args().config))
    except ConfigurationError as exc:
        parser.exit(2, f"{exc}\n")
    except KeyboardInterrupt:
        return
    except Exception:
        parser.exit(1, "启动或对话失败，请检查配置、网络与模型凭据。\n")
