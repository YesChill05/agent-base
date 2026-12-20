import asyncio

from agentscope.agent import Agent

from .plugins import assemble


async def create_agent_async(*, plugins=(), **options) -> Agent:
    return Agent(**await assemble(plugins, options))


def create_agent(*, plugins=(), **options) -> Agent:
    if not any(item.enabled for item in plugins):
        return Agent(**options)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(create_agent_async(plugins=plugins, **options))
    raise RuntimeError("Use await create_agent_async(...) inside an event loop")
