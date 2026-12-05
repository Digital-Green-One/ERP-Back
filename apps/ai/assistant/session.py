"""Everything about the person and company being served that one request needs, worked out once: the context, which tools
this user is offered, and the system prompt. Building it reads the module switches, the report catalog and the user's
permissions, so it is built once per request and passed around, not rebuilt by each step."""
from dataclasses import dataclass, replace

from apps.core.system.services import ModuleService, is_platform_admin

from . import tools as toolbox
from .context import SessionContext, build_context
from .prompt import SYSTEM_PROMPT
from .tools import remote as remote_tools


@dataclass(frozen=True)
class Session:
    user: object
    context: SessionContext
    tools: dict                      # {name: Tool} offered to this user, in the tool table's order
    definitions: list                # the same, as the model API takes them
    system: str                      # the system prompt with the session context

    @classmethod
    def build(cls, user) -> 'Session':
        """For `user` in the company being worked for (call inside the company's scope)."""
        states = ModuleService.enabled_map(as_platform_admin=is_platform_admin(user))
        context = build_context(user, states)
        # our own tools first, then the tools of connected MCP servers the administrator switched on (a stable order)
        tools = {t.name: t for t in (*toolbox.offered(user, context, states), *remote_tools.offered(user, context, states))}
        context = replace(context, tools=tuple(tools))      # tools that look at other tools (analysis) see what is offered
        return cls(user, context, tools, [t.definition() for t in tools.values()], f"{SYSTEM_PROMPT}\n{context.render()}")
