# AI assistant

The assistant answers questions about the company's own data ("which customers owe us money?", "cash balances", "who is
late today?") and can **propose** a few changes that the user must approve. It is **part of this project**: one more
app (`apps/ai/assistant`), the same server, the same database, the same login, a page called **Assistant** in the same
frontend. There is no second service to run. The only outside dependency is the AI provider's API (Anthropic), reached
with a key you set on the server.

## How it works

```
 browser ──Bearer <your token>──▶ POST /api/v1/assistant/chat/  (answers as server-sent events)
                                     │  the model (Anthropic) decides which tool to use
                                     ▼
                         the ERP's own REST API, called in-process with YOUR token
                         (permissions, company, switched-off modules, validation: all enforced as for any client)
```

- **It can do only what the user can do.** Every tool is a call of this API made with the user's own token, through the
  full middleware stack. A seller's assistant gets "not allowed" for payroll because the API says so, not because
  of a second set of rules. A module switched off for the company answers 403, as everywhere.
- **It depends on `auth` only.** In `common/boundaries.py` the `ai` service may use `auth` and nothing else; it imports no
  finance, hr or scm code. The boundary test fails if that changes. Because it talks to the others through their
  API, it can be moved to its own host later by swapping `InProcessGateway` (apps/ai/assistant/gateway.py) for an HTTP
  one: nothing else changes.
- **Only the tools the user may use are offered to the model.** Each tool's module and permission are read from the real route
  it calls, so a seller is never told that payroll tools exist, and a company with manufacturing off never hears of
  machines. The session context (company, user, currency, time zone, modules on and off, reports this user may open)
  is put in the prompt.
- **Changes wait for approval.** If the model asks to create a purchase order or record an expense, nothing runs. The
  exact action is stored and shown on screen; approving runs those stored arguments through the API as the user;
  rejecting (or just asking something else) cancels it. The browser can only say yes or no.
- **Conversations are private.** Each belongs to one user in one company and nobody else can open it, not even an
  admin (they can hold payroll answers). The stored history is always valid to send back to the model: a turn is saved
  only when it ends or pauses for approval.

## Code layout (`apps/ai/assistant/`)

| File | Job |
|---|---|
| `views.py`, `urls.py`, `serializers.py` | the API: status, chat and resume (server-sent events), the caller's own conversations |
| `agent.py` | only the loop: question → model → tools → answer, pausing when a change needs approval |
| `session.py` | who, which company, which tools this user is offered, the system prompt: built **once per request** |
| `llm/` | the model behind one interface; one file per provider (`anthropic_provider.py`) |
| `tools/` | what the assistant can ask of the ERP: `engine.py` (how a tool is declared, offered and run) and one table per area (`inventory`, `sales`, `due_collection`, `purchasing`, `money`, `accounting`, `people`, `payroll`, `reports`) |
| `gateway.py` | the only way out: the ERP's own REST API, called as the user (`InProcessGateway`) |
| `approvals.py` | approving or rejecting a proposed change (runs the stored arguments) |
| `store.py` | the only code that reads or writes conversations and pending changes |
| `history.py`, `prompt.py`, `context.py` | message blocks (what is resent, what the screen shows), the prompt text, the session context |
| `models.py`, `manifest.py` | `Conversation`, `Message`, `PendingAction`; the module, feature and permission entity |

The tool tables stay inside this app on purpose (not in the other apps' manifests): that keeps the `ai` service dependent on
`auth` only, and they move with it if it is ever split out.

## Adding things

**A tool**: add one row to the table of its area in `tools/` (a new area: a new file there, listed in `tools/__init__.py`):

```python
Tool('get_supplier_statement', 'A supplier\'s statement: every bill and payment with the running balance.',
     '/suppliers/{supplier_id}/statement/', (ID('supplier_id', 'Supplier id from search_suppliers', required=True),)),
```

Its module and permission are read from the route, so it is offered to the right people without anything else; a
custom `run=` handles the rare case where one plain API call is not enough. The "every read tool" test fails until the
new tool has a real call there. Add new tools at the END of their area: the tool list is part of the prompt the model
API caches.

**A model provider**: a class with `configured()`, `from_settings()` and `stream()` (see `llm/base.py`; the content-block
format is the contract, so a provider for another API converts at its edge), added to `PROVIDERS` in `llm/__init__.py`
(or `register_provider(name, cls)`), then `ASSISTANT_PROVIDER=<name>`. Nothing else knows which one runs.

## Setting it up

1. `pip install -r requirements.txt` (adds `anthropic`), then `python manage.py migrate`.
2. Put the key in the server's `.env`: `ANTHROPIC_API_KEY=...` (optional: `ASSISTANT_PROVIDER` (default `anthropic`), `ASSISTANT_MODEL`, `ASSISTANT_MAX_STEPS`).
3. Nothing else for permissions: `migrate` gives the `assistant.chat.*` permissions to each company's **Everyone** group
   (a data migration, once), and a new company gets them with its starter groups. A company that later takes them away keeps it.
4. Restart. With gunicorn use threads (the Dockerfile does): an answer is streamed and keeps its worker busy for a few seconds.

Without a key the Assistant page says "not set up" and everything else works as before.

## Switches (per company, in the app)

| Where | What |
|---|---|
| Settings › Modules › **AI assistant** | turn the whole assistant off for the company (the page, menu item and API disappear) |
| Settings › Features › **Assistant may propose changes** | off = it only answers questions (no change tools are offered) |
| Access (roles / groups) | `assistant.chat.view` / `create` / `delete`; every staff member has them through *Everyone* by default |
| Platform admin | can take the module away from a company |

## What it can do

Read: products and stock, sales orders, customers and their statements, **dues and due collections**, purchase orders
and suppliers, money accounts, **cash balances and the cash book**, expenses, the chart of accounts, ledger and journal,
employees, attendance, leave, payroll runs, payslips and advances, and every report the user may open (sales, profit
and loss, receivables, payables, stock valuation, trial balance, income statement, balance sheet, ledger check,
headcount, payroll summary …). Lists are shortened for the model; totals come from the reports.

Write, **only after the user approves the exact action**: create a purchase order, record an expense. It cannot approve,
pay, void, edit or delete anything, and it does not record collections (they create payments that cannot be undone): those
stay screen actions. Whatever it does appears in the ERP as the signed-in user, and the approved or rejected action is
kept in `PendingAction`.

Not included (they were in the separate prototype): running Python in a sandbox, searching uploaded company documents,
an MCP server and multi-agent routing. Each would be added as its own piece when needed.

## API

| Route | |
|---|---|
| `GET /assistant/status/` | is a key set, may it propose changes |
| `POST /assistant/chat/` `{message, conversation_id?}` | streams `tool` · `token` · `approval` · `done` · `error` events (`thread_id` = the conversation id) |
| `POST /assistant/chat/resume/` `{conversation_id, approved}` | the user's decision on the proposed change; streams the rest |
| `GET /assistant/conversations/`, `GET …/{id}/`, `DELETE …/{id}/` | the caller's own conversations; opening one returns its messages and any change waiting |

## When this API grows

A new endpoint is not visible to the assistant until a tool exists for it: one row in the right table under `apps/ai/assistant/tools/`. The tests
(`apps/ai/assistant/tests.py`) fail if a read tool is not exercised there, and run every tool against the real
endpoints; reports need nothing, because `get_report` follows the report catalog.

## Tests

`python manage.py test apps.ai` runs without a key: the model is a script. They check every tool against the real API,
the permission / module / feature rules, that a change waits for approval and is made only after it (never on reject),
that history stays valid for the model API, that the streamed part keeps the company scope, and that one user (or company)
cannot reach another's conversation. No conversation with the real model is part of them.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| No **Assistant** in the menu | the module is off for the company, or the user's role lacks `assistant.chat.create` (the company removed it from *Everyone*) |
| "The assistant is not set up" | `ANTHROPIC_API_KEY` is empty on the server |
| "…key was refused" | the key is wrong or revoked |
| "The assistant is busy" | the provider's rate limit; try again |
| An answer stops after a few seconds behind a proxy | the proxy buffers or times out streams: allow long responses (nginx: `proxy_buffering off`, a longer `proxy_read_timeout`) |
| "…not allowed to do this" | the role lacks that permission, the module is off, or the company was closed to the user |
