"""Analysis: SQL or Python over data the user may see, run in the sandbox (read-only: it changes nothing anywhere).

The data is never read from the database: each source is one of the list tools the user is offered, fetched page by page
through the ERP's own API as the user (permissions, company and module switches apply as for any call), loaded into an
in-memory SQLite database INSIDE the sandbox, and the model's SQL runs there. So SQL works the same on SQLite and
PostgreSQL, a seller cannot load payroll, and nothing can reach the real database or other companies' rows.
"""
import json
import re

from django.conf import settings

from .. import sandbox
from .engine import MAX_ROWS, P, Param, Tool, _clean, fetch_rows

TABLE = re.compile(r'^[a-z][a-z0-9_]{0,39}$')
MAX_SOURCES = 5
SQL_ROWS = 200


def _last_line(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1][:300] if lines else ''


def _analyze(gateway, args, ctx):
    from . import BY_NAME                                      # the tools table (imported late: it imports this module)

    sql, code = args.get('sql'), args.get('python')
    if bool(sql) == bool(code):
        raise ValueError("Give exactly one of 'sql' or 'python'.")
    sources = args['sources']
    if len(sources) > MAX_SOURCES:
        raise ValueError(f"At most {MAX_SOURCES} sources.")
    cap, tables, loaded = settings.ASSISTANT_ANALYSIS_MAX_ROWS, {}, {}
    for source in sources:
        table, name = str(source.get('table', '')), source.get('tool')
        if not TABLE.match(table):
            raise ValueError(f"Table name '{table}' must be lowercase letters, digits and _ (starting with a letter).")
        if table in tables:
            raise ValueError(f"Table name '{table}' is used twice.")
        tool = BY_NAME.get(name)
        if tool is None or name not in ctx.tools or tool.write or name == 'analyze_data':
            raise ValueError(f"'{name}' is not a list tool you can use as a source here.")
        rows, more = fetch_rows(tool, _clean(tool, source.get('args') or {}), gateway, ctx, cap)
        tables[table] = rows
        columns = []
        for row in rows[:SQL_ROWS]:
            columns += [k for k in row if k not in columns]
        loaded[table] = {'rows': len(rows), 'more_rows_exist': more, 'columns': columns}

    job = {'mode': 'sql', 'sql': sql, 'max_rows': SQL_ROWS, 'tables': tables} if sql else \
          {'mode': 'python', 'code': code, 'tables': tables}
    try:
        result = sandbox.get_sandbox().run(job, settings.ASSISTANT_SANDBOX_TIMEOUT_SECONDS)
    except sandbox.SandboxUnavailable as exc:
        raise ValueError(str(exc)) from exc
    if result.timed_out:
        raise ValueError(f"Stopped after {settings.ASSISTANT_SANDBOX_TIMEOUT_SECONDS:.0f}s: make the question smaller.")
    if result.exit_code != 0:
        raise ValueError(f"The {'query' if sql else 'code'} failed: {_last_line(result.stderr) or 'exit ' + str(result.exit_code)}")
    if sql:
        try:
            answer = json.loads(result.stdout)
        except ValueError:
            raise ValueError('The query gave no result.') from None
        return {'loaded': loaded, **answer}
    return {'loaded': loaded, 'output': result.stdout, **({'stderr': result.stderr} if result.stderr.strip() else {})}


def _sandbox_available(user, ctx, module_states):
    """Offered when a sandbox works here. The sources are checked against the tools offered to this user when it runs."""
    return sandbox.available()


TOOLS = (
    Tool('analyze_data',
         'Count, total, group, rank or compare MANY records with SQL (SQLite dialect) or Python (standard library), safely, '
         'when the numbers cannot be read off the 25 rows a list tool shows. Each source loads one list tool\'s records '
         '(all pages, as the user may see them) into a table; the columns are the record fields (nested lists are JSON text; '
         'amounts like "150.00" are numbers). Not sure of the fields? first run  SELECT * FROM <table> LIMIT 3. '
         'Give exactly one of sql (a single SELECT) or python (prints its answer; the tables are in the variable '
         '`tables`: {name: [row dict]}). It cannot reach the database, the network or any file, and it changes nothing.',
         '', (
             P('sources', 'The data to load', type='array', required=True, schema={
                 'type': 'array', 'minItems': 1, 'maxItems': MAX_SOURCES,
                 'items': {'type': 'object', 'required': ['table', 'tool'], 'properties': {
                     'table': {'type': 'string', 'description': 'A name for the table, e.g. orders'},
                     'tool': {'type': 'string', 'description': 'A list tool, e.g. list_sales_orders'},
                     'args': {'type': 'object', 'description': "That tool's arguments, e.g. a date range or a search"}}}}),
             P('sql', 'One SELECT over the tables'),
             P('python', 'Python code that prints the answer'),
         ), run=_analyze, available=_sandbox_available),
)
