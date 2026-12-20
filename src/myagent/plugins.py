from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from agentscope.middleware import MiddlewareBase
from agentscope.tool import ToolBase, Toolkit
from pydantic import BaseModel, ValidationError

from .config import PluginConfig

ROOT = Path(__file__).resolve().parents[2] / "plugins"


def load_plugin(name: str):
    source = ROOT / name / "plugin.py"
    if not name.isidentifier() or source.resolve() != source or not source.is_file():
        raise ValueError(f"Unknown plugin {name}")
    spec = spec_from_file_location(f"plugins.{name}.plugin", source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    if not issubclass(module.Settings, BaseModel) or module.Settings.model_config.get("extra") != "forbid":
        raise TypeError(f"{name}.Settings must forbid extra fields")
    return module


def isolated_toolkit(toolkit: Toolkit | None) -> Toolkit:
    if toolkit is None:
        return Toolkit()
    # Copy the registry, preserving caller-owned tools and live MCP clients.
    components = {
        id(item): item
        for group in toolkit.tool_groups
        for item in (*group.tools, *group.mcps, *group.skills_or_loaders)
    }
    return deepcopy(toolkit, components)


async def assemble(plugins: list[PluginConfig], options: dict):
    seen = set()
    tools = {}
    middlewares = list(options.get("middlewares") or [])
    toolkit = options.get("toolkit")
    for item in plugins:
        if not item.enabled:
            continue
        if item.name in seen:
            raise ValueError(f"Duplicate plugin {item.name}")
        seen.add(item.name)
        module = load_plugin(item.name)
        try:
            settings = module.Settings.model_validate(item.settings)
        except ValidationError as exc:
            fields = [".".join(map(str, (item.name, *err["loc"]))) for err in exc.errors()]
            raise ValueError("Invalid plugin settings " + ", ".join(fields)) from None
        component = module.build(settings)
        if isinstance(component, MiddlewareBase):
            middlewares.append(component)
        elif isinstance(component, ToolBase):
            name = component.name
            if name in tools or (toolkit is not None and await toolkit.get_tool(name) is not None):
                raise ValueError(f"{item.name} duplicate tool {name}")
            tools[name] = component
        else:
            raise TypeError(f"{item.name}.build returned unsupported component")

    if seen:
        isolated = isolated_toolkit(toolkit)
        if tools:
            await isolated.add_tool(list(tools.values()))
        options.update(toolkit=isolated, middlewares=middlewares)
    return options
