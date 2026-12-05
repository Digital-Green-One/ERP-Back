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
| `llm/` | the model behind one interface: `anthropic_provider.py`, `openai_compat.py` (OpenRouter, Google, OpenAI, Groq, Ollama, any OpenAI-style server) and the optional `langchain_provider.py` |
| `tools/` | what the assistant can ask of the ERP: `engine.py` (how a tool is declared, offered and run) and one table per area (`inventory`, `sales`, `due_collection`, `purchasing`, `money`, `accounting`, `people`, `payroll`, `reports`, `analysis`, `knowledge`) |
| `sandbox/` | where model-written SQL / Python runs: bubblewrap, never the server's own process |
| `guardrails.py`, `observability.py` | the rate limit; the metadata-only trace of every turn (and optional OpenTelemetry spans) |
| `mcp/` | MCP both ways: `server.py` (our tools offered to other apps, read-only) and `client/` (the assistant using other servers' tools): `safety.py` (where it may connect), `transport.py` (a small `Transport` interface and the HTTP one), `client.py` (the protocol on any transport), `errors.py`; `protocol.py` is what both share |
| `tools/remote.py` | turns the saved connections into assistant tools (one query, no network when a session is built) |
| `knowledge.py` | optional company documents: chunking and BM25 search |
| `gateway.py` | the only way out: the ERP's own REST API, called as the user (`InProcessGateway`) |
| `approvals.py` | approving or rejecting a proposed change (runs the stored arguments) |
| `store.py` | the only code that reads or writes conversations and pending changes |
| `history.py`, `prompt.py`, `context.py` | message blocks (what is resent, what the screen shows), the prompt text, the session context |
| `models.py`, `manifest.py` | `Conversation`, `Message`, `PendingAction`, `TurnTrace`, `KnowledgeDocument`, `KnowledgeChunk`, `McpConnector`; the module, features and permission entities |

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

**Switching the model service** is a setting, see [Model providers](#model-providers). **Adding a provider later** takes the
smallest of three ways, and none of them changes the assistant itself (nothing else knows which provider runs):

1. **Another OpenAI-style service** (most are): one small subclass of `OpenAICompatibleLLM` in `llm/openai_compat.py`: a `name`,
   a `default_base_url`, and the names of its key and URL settings. It registers itself; its key and URL are read from Django settings
   or, if absent, the environment, so `settings.py` needs no edit. Then add it to `PROVIDERS` (or `register_provider(name, cls)`).
2. **Any other API, in this repo:** a class with `configured()`, `from_settings()` and `stream()` (see `llm/base.py`; the content-block
   format is the contract, so a provider for another API converts at its edge), added to `PROVIDERS` in `llm/__init__.py`.
3. **Outside this repo:** put that class in your own package and set `ASSISTANT_PROVIDER=mypackage.module:MyProvider`. It is
   imported and checked on first use; a wrong path gives "not set up", never a crash.

Or use **LangChain** and get most vendors for free: see [LangChain](#langchain-optional).

## Setting it up

1. `pip install -r requirements.txt` (adds `anthropic`), then `python manage.py migrate`.
2. Put the key in the server's `.env`: `ANTHROPIC_API_KEY=...` for the default, or choose another provider (see [Model providers](#model-providers)): for example `ASSISTANT_PROVIDER=openrouter`, `OPENROUTER_API_KEY=...`, `ASSISTANT_MODEL=google/gemini-2.0-flash-001`.
3. Nothing else for permissions: `migrate` gives the `assistant.chat.*` permissions to each company's **Everyone** group
   (a data migration, once), and a new company gets them with its starter groups. A company that later takes them away keeps it.
4. Restart. With gunicorn use threads (the Dockerfile does): an answer is streamed and keeps its worker busy for a few seconds.

Without a configured provider the Assistant page says "not set up" and everything else works as before.

## Switches (per company, in the app)

| Where | What |
|---|---|
| Settings › Modules › **AI assistant** | turn the whole assistant off for the company (the page, menu item and API disappear) |
| Settings › Features › **Assistant may propose changes** | off = it only answers questions (no change tools are offered) |
| Access (roles / groups) | `assistant.chat.view` / `create` / `delete`; every staff member has them through *Everyone* by default |
| Platform admin | can take the module away from a company |

## Model providers

The assistant is not tied to one vendor. Pick the provider in `.env`:

| `ASSISTANT_PROVIDER` | Needs | Example `ASSISTANT_MODEL` |
|---|---|---|
| `anthropic` (default) | `ANTHROPIC_API_KEY` | *(empty = Claude Sonnet)* |
| `openrouter` | `OPENROUTER_API_KEY` | `google/gemini-2.0-flash-001`, `anthropic/claude-sonnet-4.5`, `meta-llama/llama-3.3-70b-instruct` |
| `google` (Gemini) | `GOOGLE_API_KEY` (or `GEMINI_API_KEY`) | `gemini-2.0-flash` |
| `openai` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `groq` | `GROQ_API_KEY` | `llama-3.3-70b-versatile` |
| `ollama` (a model on your own server) | nothing; `OLLAMA_BASE_URL` if not `http://127.0.0.1:11434/v1` | `llama3.1` |
| `openai_compatible` | `ASSISTANT_BASE_URL` (+ `ASSISTANT_API_KEY` if it wants one) | whatever the server serves: vLLM, LM Studio, llama.cpp, Together, DeepSeek, Mistral, a company gateway |
| `langchain` (optional extra) | `ASSISTANT_LANGCHAIN_MODEL` and the vendor's package | `openai:gpt-4o-mini`; for vendors without an OpenAI-style API |

Everything except Anthropic goes through one dependency-free provider (`llm/openai_compat.py`): plain HTTP to an OpenAI-style
`/chat/completions` endpoint, so there is nothing to install and every provider behaves the same: streaming, tool calls, the
usage report, approvals, guardrails. A `<NAME>_BASE_URL` setting (`OPENROUTER_BASE_URL`, `GOOGLE_BASE_URL`, …) points a provider at a
proxy or another region. The status screen shows which provider and model are in use (never a key), and each usage trace records the model.

Things to know before choosing:
- **The model must support tool calling.** Without it the assistant can only chat and cannot look anything up. Large hosted models
  do; small local ones (Ollama) often call tools unreliably, so test with your own questions.
- **Quality and cost differ a lot between models.** The assistant's rules (answer only from tool data, ask for approval) are in the
  prompt, which weaker models follow less well. The approval step and the permissions are enforced by the server, not by the model, so
  a weaker model can be less helpful but never less safe.
- **Where the data goes.** The questions and the ERP data the assistant reads are sent to the provider you choose. With `ollama` or your
  own `openai_compatible` server they stay on your network.
- Prompt caching (a saving on long conversations) is used with Anthropic only for now.

## Switches at a glance

| Feature (Settings › Features) | Default | What it does |
|---|---|---|
| Assistant may propose changes | on | the two change tools (purchase order, expense), each waiting for approval |
| Assistant usage limits | 10 per minute, 300 per day per person | questions allowed (0 = unlimited) |
| MCP access | **off** | lets an MCP client read ERP data with the user's own token |
| Company documents | **off** | search documents an administrator uploads |
| External tools (MCP servers) | **off** | the assistant may use the tools of other MCP servers, each switched on by an administrator ([below](#using-other-mcp-servers-connections)) |

Server settings (`.env`): `ASSISTANT_PROVIDER`, `ASSISTANT_MODEL`, the provider's key (`ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`, …), `ASSISTANT_MAX_STEPS`, `ASSISTANT_SANDBOX`,
`ASSISTANT_SANDBOX_TIMEOUT_SECONDS`, `ASSISTANT_SANDBOX_MEMORY_MB`, `ASSISTANT_ANALYSIS_MAX_ROWS`, `ASSISTANT_KNOWLEDGE_MAX_DOCUMENTS`.

## Analysis: SQL and Python over your data, in a sandbox

For "how many…", "total by customer", "top 10…" over more rows than a list tool shows, the assistant uses `analyze_data`:
it names the list tools to load (one per table) and writes one SQL `SELECT` (SQLite dialect) or a Python snippet.

- **The data comes through the API, not from the database.** Each source is a list tool the user is offered, fetched page by
  page (up to `ASSISTANT_ANALYSIS_MAX_ROWS` per source) as the user: their permissions, their company, module switches.
  It is loaded into an in-memory SQLite inside the sandbox and the query runs there. So it works the same on SQLite and
  PostgreSQL, a seller cannot load payroll, and nothing can reach another company's rows.
- **Why not SQL on the live database?** Raw SQL skips the company filter and every permission: a seller could read payroll or
  another company's rows. If you ever need it, it must be done with PostgreSQL row-level security and a read-only role,
  which is a separate decision; this design does not need it.
- **What the SQL may do:** read and use built-in functions. `ATTACH`, `PRAGMA`, `CREATE`, `INSERT`, `UPDATE`, `DELETE`, extensions
  are refused (an SQLite authorizer inside the sandbox), and a time limit stops runaway queries. Amounts sent as `"150.00"` are
  numbers; ids, codes and phone numbers stay text; nested lists are JSON text.
- **Python mode** has the standard library only (the system Python): no pandas.

### The sandbox (bubblewrap)

Model-written code runs only in [bubblewrap](https://github.com/containers/bubblewrap): no daemon, no image, a few milliseconds.

| Rule | |
|---|---|
| Files | only the system Python runtime, read-only; the project, `.env`, the database, `/home`, `/var` do not exist inside |
| Environment | empty: `ANTHROPIC_API_KEY` and `DJANGO_SECRET_KEY` are not inherited |
| Network | none |
| Limits | memory (`ASSISTANT_SANDBOX_MEMORY_MB`), CPU time, file size; a wall-clock timeout kills the whole process group; output is cut |
| Fallback | **none**: it is probed once at start; if bubblewrap is missing or the kernel does not allow it, the analysis tool is not offered and `/assistant/status/` says `sandbox: null` |

Install it with `apt install bubblewrap` (Debian / Ubuntu). It needs unprivileged user namespaces: normal Linux servers have them;
inside Docker they are usually blocked (run the container with a seccomp profile that allows them, or run the app on the host).
There is no Docker-in-Docker backend. Fork bombs are bounded by the timeout, not prevented: it is a strong sandbox, not a VM.

## Guardrails

- **Rate limit** per person (the *usage limits* feature), checked **before** any model is called; approving a change is not a new question.
- **Tool results are data.** What the ERP returns is wrapped in `<erp_data>` and the prompt says nothing inside is an instruction
  (a customer name or note could try "ignore your rules").
- **Hard caps:** question length, steps per question, rows shown to the model, analysis rows and time, document size and count.
- **Analysis and search are read-only;** only the two change tools exist, and they wait for approval.

## Observability

Every question, approval decision and MCP tool call writes one `TurnTrace`: who, how long, model calls, tokens (input, output,
cached), each tool with its duration and whether it failed, how it ended. **Never message text**, because conversations can hold
payroll answers. `GET /assistant/usage/?days=30` (managers and admins) shows totals, by person, by day and the busiest tools.
One structured log line per turn goes to the `erp.assistant` logger.

OpenTelemetry is optional: the code emits spans for the turn, each model call and each tool call (attributes only). Install
`opentelemetry-sdk` and an exporter (`requirements-optional.txt`) and set the standard `OTEL_*` variables; without them the calls do nothing.

## MCP (optional)

`POST /api/v1/assistant/mcp/` speaks MCP (JSON-RPC: `initialize`, `tools/list`, `tools/call`, `ping`) so Claude Desktop, Claude Code or
any MCP client can read ERP data. Switch the **MCP access** feature on first. It uses the same login and rules as the chat (staff only,
the module switch, the user's permissions, only the tools the user is offered), with two differences on purpose: **read tools only**
(an MCP client runs a tool at once, so there is no approval step; changes and the sandbox stay chat-only) and tool results are marked as data.
Each tool call appears in the usage report.

The client sends `Authorization: Bearer <access token>`. Access tokens last 12 hours (`JWT_ACCESS_HOURS`), so for now the client's
token has to be refreshed by hand; a long-lived personal token is a sensible next step if you use this daily.

## Using other MCP servers (connections)

The opposite of the section above: instead of other apps using our tools, the assistant uses the tools of **other** MCP servers (a
documents server, a ticket system, a company gateway …). Switch the feature **External tools (MCP servers)** on, then in
**Assistant administration › External tools** add a connection: a short **name**, the server's **https address**, and optionally
the **name of a token variable** (see below). Press **Refresh tools** to read what the server offers, then choose for each tool what the assistant may do:

| Choice | What happens |
|---|---|
| **Not use it** (every tool starts here) | the assistant never hears of it |
| **Ask me first** | every call waits on an approval card showing the exact arguments, like a change in the ERP; nothing leaves the ERP until the user approves. Hidden when the company does not let the assistant propose changes |
| **Run directly** | runs at once. For tools that only look things up. The server's own "read-only" label is shown next to a tool but is never trusted |

Why it is built this way: a connected tool runs **outside the ERP's permissions and company filter**, and its answers are text written
by someone else. ERP data, plus untrusted text, plus a tool that can send data out, is how data leaks, so what leaves is always the
administrator's choice, tool by tool, and (unless marked as a direct read) the user's approval, call by call.

What is enforced:
- **No secret in the database.** The token is read from a server environment variable whose name must start with `MCP_TOKEN_`
  (`MCP_TOKEN_DOCS=... in .env`), so a connection can never be pointed at another secret such as the Django key. The screen shows only
  whether the variable is set. The user's own ERP token is never sent to a connected server.
- **Careful transport** (`mcp/client/safety.py` and `transport.py`): https only; no private-network addresses (loopback, private, link-local such as the cloud
  metadata address, reserved); the connection goes to the address that was checked; redirects are not followed; no credentials in the address;
  a deadline (`ASSISTANT_MCP_TIMEOUT_SECONDS`, 15) and an answer size limit (`ASSISTANT_MCP_MAX_BYTES`, 1 MB); the server's error text is never passed on.
  A server on your own network (or plain http) needs `ASSISTANT_MCP_ALLOW_PRIVATE=1`: say so in `.env` on purpose.
- **Results are marked** `<external_data source="name">` (errors too), a closing tag inside them cannot end the wrapper, and the prompt says nothing inside is an instruction.
- **Limits:** `ASSISTANT_MCP_MAX_CONNECTORS` (10) connections and `ASSISTANT_MCP_MAX_TOOLS` (20) switched-on tools per company (each tool is sent to the model with every question).
- Tool names are `mcp_<connection>__<tool>`; they appear in the usage report like any tool, never with their content. Our own MCP server never re-offers them.

What it speaks: MCP "Streamable HTTP" (2025-03-26), tools only (no resources or prompts), no token or a bearer token (no OAuth), remote servers
only (no stdio: that would start programs on this server). Each call connects, runs and disconnects. Another way to reach a server
(a local process, a queue) is one more class with the `Transport` interface's single `send` method, handed to `McpClient(transport=...)`: the protocol code does not change. Who may use the connected tools: everyone who
may use the assistant (the administrator's per-tool choice is the gate), so connect only systems you would let every staff member reach through it.
Managers need `python manage.py seed_access --reset` once to get the new `assistant.connectors.*` permissions (company admins have them already).

## Company documents (optional)

Switch on **Company documents**, then managers and admins upload policies and procedures (`POST /assistant/knowledge/` with
`{title, text}`; the same title replaces; `GET` lists, `DELETE /{id}/` removes). The assistant then gets `search_knowledge` and
names the document it used. Search is plain BM25 over chunks, in Python: no extra packages, the same on any database, Bangla
and English; it is meant for a company's policy folder (thousands of chunks). Embeddings could replace the ranking later.

## LangChain (optional)

`ASSISTANT_PROVIDER=langchain` and `ASSISTANT_LANGCHAIN_MODEL=openai:gpt-4o-mini` (or `google_genai:…`, `ollama:…`) use any LangChain chat
model as the assistant's model; install `langchain` and the vendor's package from `requirements-optional.txt`. LangChain is the **model layer**
only: the loop, approvals, tools, storage and guardrails stay ours. The conversion code is tested with a fake LangChain model; a real vendor
model has not been run here.

**LangGraph is not used, on purpose.** Its checkpointer and `interrupt` would duplicate what `PendingAction` and the conversation store already
do inside our tenant and permission rules, and the loop is about 100 lines. If you later want several specialist agents, a graph can be added
around the same tools and store without changing them.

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

Also: SQL / Python analysis over everything the user may list (sandboxed), search in company documents, and an MCP server (all above).
Not included: multi-agent routing and a LangGraph engine (see above), live-database SQL (see above), semantic (embedding) search.

## API

| Route | |
|---|---|
| `GET /assistant/status/` | is the provider set up, which provider and model, may it propose changes, which sandbox works (`bwrap` or null) |
| `GET /assistant/usage/?days=30` | cost and activity of the company's assistant (managers, admins) |
| `POST /assistant/mcp/` | MCP (JSON-RPC), read-only, when the feature is on |
| `GET/POST /assistant/knowledge/`, `DELETE …/{id}/` | company documents (managers, admins) |
| `GET/POST /assistant/connectors/`, `PATCH/DELETE …/{id}/`, `POST …/{id}/refresh/`, `PUT …/{id}/tools/` | connections to other MCP servers (managers, admins) |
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
that history stays valid for the model API, that the streamed part keeps the company scope, that one user (or company)
cannot reach another's conversation, and (for connections) the protocol client against a real local MCP server: handshake and session id, JSON and
event-stream replies, refused tokens, redirects, timeouts, oversized answers, private addresses, and that an approval-mode tool waits. No conversation with the real model is part of them.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| No **Assistant** in the menu | the module is off for the company, or the user's role lacks `assistant.chat.create` (the company removed it from *Everyone*) |
| "The assistant is not set up" | `ANTHROPIC_API_KEY` is empty on the server |
| "…key was refused" | the key is wrong or revoked |
| "The assistant is busy" | the provider's rate limit; try again |
| An answer stops after a few seconds behind a proxy | the proxy buffers or times out streams: allow long responses (nginx: `proxy_buffering off`, a longer `proxy_read_timeout`) |
| "…not allowed to do this" | the role lacks that permission, the module is off, or the company was closed to the user |
