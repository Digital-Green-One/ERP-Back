"""
The assistant's tools, joined: `TOOLS` (the order is stable on purpose: the tool list is part of the prompt the model
API caches), `BY_NAME`, `WRITE_TOOL_NAMES`, and the engine's `offered` / `execute` / `requirements` / `trim`.

One module per area of the ERP, each a table: inventory, sales, due_collection, purchasing, money, accounting, people,
payroll, reports, analysis, knowledge. How a tool is declared and run, and why a user is offered only some of them: engine.py.
"""
from . import (accounting, analysis, due_collection, inventory, knowledge, money, payroll, people, purchasing, reports,
               sales)
from .engine import MAX_ROWS, Param, Tool, execute, offered as _offered, trim

TOOLS: tuple[Tool, ...] = (
    *inventory.TOOLS, *sales.TOOLS, *due_collection.TOOLS, *purchasing.TOOLS, *money.TOOLS,
    *accounting.TOOLS, *people.TOOLS, *payroll.TOOLS, *reports.TOOLS, *analysis.TOOLS,
    *knowledge.TOOLS,
)
BY_NAME: dict[str, Tool] = {t.name: t for t in TOOLS}
WRITE_TOOL_NAMES = frozenset(t.name for t in TOOLS if t.write)


def requirements(name: str) -> tuple[tuple[str, ...], str | None]:
    """(modules, permission code) a tool needs, read from its route."""
    return BY_NAME[name].requirements()


def offered(user, ctx, module_states) -> list[Tool]:
    """The tools to show the model for this user, in this company."""
    return _offered(TOOLS, user, ctx, module_states)


__all__ = ['BY_NAME', 'MAX_ROWS', 'Param', 'TOOLS', 'Tool', 'WRITE_TOOL_NAMES', 'execute', 'offered', 'requirements', 'trim']
