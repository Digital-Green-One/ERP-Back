# MCP: the ERP as a server and as a client

MCP (Model Context Protocol) is a standard way for an AI app to use tools that live somewhere else. This ERP speaks it in
**both directions**:

```
  Claude Desktop / Claude Code                         other systems (documents, tickets …)
  (or any MCP client)                                  (any MCP server)
          │                                                    ▲
          │  1. ERP as a SERVER                                │  2. ERP as a CLIENT
          ▼                                                    │
   ┌──────────────────────────────────────────────────────────────────┐
   │  ERP  ·  AI assistant                                            │
   │  its tools = the ERP's own API, run as the signed-in user        │
   └──────────────────────────────────────────────────────────────────┘
```

| | **1. ERP as an MCP server** | **2. ERP as an MCP client** |
|---|---|---|
| Who uses whom | Other AI apps use **our** tools | Our assistant uses **other systems'** tools |
| What it gives you | Ask Claude Desktop or Claude Code about your ERP data | Ask the ERP assistant about the ERP **and** a connected system in one chat |
| Direction of data | ERP data goes out to the app **the user** chose | Parts of a question go out to the system **an administrator** connected |
| Can it change data? | **No**: read tools only | Only when the administrator allows it, with the user's approval per call |
| Feature switch (per company) | **MCP access** (off by default) | **External tools (MCP servers)** (off by default) |
| Where | `POST /api/v1/assistant/mcp/` | Assistant administration › **External tools** |
| Code | `apps/ai/assistant/mcp/server.py` | `apps/ai/assistant/mcp/client/`, `tools/remote.py` |

Both are optional. A company that switches neither on has the assistant exactly as before, and neither costs anything while off.

Both sit on the assistant's one rule: **a tool can never do more than the signed-in user may do in the app**, because our own tools
are calls of the ERP's REST API with the user's token (permissions, company and module switches all apply). The client side is
the one place that rule cannot hold for the *other* system, which is why it is built so carefully (below).

---

## 1. The ERP as an MCP server

### What it is for
Someone who already works in Claude Desktop or Claude Code can ask about the company's data there ("which customers owe us the most?",
"cash balances today") without opening the ERP. It is the same set of **read tools** the in-app assistant uses.

### Set up
1. A company admin turns on **Settings › Features › MCP access**.
2. In **Assistant administration › Connect other apps** the screen shows the address and ready-made snippets:
   - Claude Code: `claude mcp add --transport http erp-unified https://YOUR-ERP/api/v1/assistant/mcp/ --header "Authorization: Bearer YOUR_TOKEN"`
   - Claude Desktop: a `mcpServers` entry using `npx -y mcp-remote <address> --header "Authorization:${ERP_AUTH}"` (the screen fills it in).
3. `YOUR_TOKEN` is the user's own ERP access token (the screen has a "Copy my access token" button). It works for 12 hours
   (`JWT_ACCESS_HOURS`), then the app needs a new one: a long-lived personal token would be a sensible next step if this is used daily.

### What it exposes, and what it never does
- The tools **this user is offered in this company**: the same list as the chat, filtered by the user's permissions and the company's module switches.
- **Read tools only.** An MCP client runs a tool the moment it asks, so there is no approval step. The two change tools
  (purchase order, expense) and the analysis sandbox are **not** offered. Changes stay a chat feature.
- It **never re-offers** the tools of systems connected in part 2: they are not ours to hand on.
- Staff only (the same access as the chat). Tool results are marked as data, not instructions.
- Each tool call is one line in the usage report (who, which tool, how long), never the content.

### Protocol
`POST /api/v1/assistant/mcp/` with JSON-RPC 2.0: `initialize`, `tools/list`, `tools/call`, `ping` (batches work; notifications get `202`).
Protocol version 2025-03-26. Tools only (no resources or prompts).

---

## 2. The ERP as an MCP client

### What it is for
The assistant can use the tools of other systems that offer an MCP server (a documents server, a ticket system, a gateway you run) in the
same conversation as the ERP's own data. For example: look up a customer's due in the ERP, then read the contract in a documents system.
Connect something only when a client has a real system worth asking about together with the ERP.

### Set up
1. A company admin turns on **Settings › Features › External tools (MCP servers)**.
2. Managers/admins open **Assistant administration › External tools** and **add a connection**:

   | Field | Meaning |
   |---|---|
   | Name | Short lowercase name (letters, digits, `_`); part of every tool name, e.g. `docs` |
   | Server address | The server's MCP address, `https://…` |
   | Token variable (optional) | The **name** of an environment variable on the ERP server that holds the token, e.g. `MCP_TOKEN_DOCS`. Put `MCP_TOKEN_DOCS=…` in the server's `.env` |

3. Press **Refresh tools**. The ERP connects, reads the tools the server offers and lists them. **Every tool starts switched off.**
4. For each tool choose what the assistant may do:

   | Choice | What happens |
   |---|---|
   | **Not use it** | The assistant never hears of the tool. |
   | **Ask me first** | Every call waits on an approval card that shows the exact arguments and the system they go to. Nothing leaves the ERP until the user approves; rejecting never calls it. Hidden when the company does not let the assistant propose changes. |
   | **Run directly** | Runs at once. For tools that only look things up. |

   A server may label a tool "read-only". The screen shows that label, but it is **never trusted**: the server declares it about itself.

The assistant then sees the tool as `mcp_<name>__<tool>` (e.g. `mcp_docs__search`). The chat shows it as "docs › search".

### Why it is built this way
A connected tool runs **outside the ERP's permissions and company filter**, and what it returns is text written by someone else.
ERP data, plus untrusted text, plus a tool that can send data out, is exactly how data leaks. So what may leave is always the
administrator's decision, tool by tool, and (unless the tool is a direct read) the user's decision, call by call.

### What is enforced

| Risk | Protection |
|---|---|
| A stored secret leaks from the database | **No secret is stored.** Only the variable's *name* is saved, and it must start with `MCP_TOKEN_`, so a connection can never be pointed at another secret such as the Django key. The screen only says whether the variable is set. The user's own ERP token is never sent to a connected server. |
| The ERP is used to reach internal services (SSRF) | https only; the host is resolved and every address must be public (no loopback, private, link-local such as the cloud metadata address, or reserved); the connection goes to the **address that was checked**; no credentials or `#` in the address; **redirects are not followed**. Checked again on every call, not only when saved. |
| A slow or endless server holds the app | One deadline for the whole operation (`ASSISTANT_MCP_TIMEOUT_SECONDS`, 15) and a size limit on every answer (`ASSISTANT_MCP_MAX_BYTES`, 1 MB). |
| The server's text tries to take control (prompt injection) | Results (errors too) are wrapped `<external_data source="name">`; a closing tag inside a result cannot end the wrapper; the prompt says nothing inside is an instruction and that ERP data is sent to such a tool only when the request needs it. |
| A tool sends data out unseen | Approval card with the exact arguments for every tool not set to "Run directly". |
| Too much surface | At most `ASSISTANT_MCP_MAX_CONNECTORS` (10) connections and `ASSISTANT_MCP_MAX_TOOLS` (20) switched-on tools per company: each tool is sent to the model with every question. |
| Error messages leak server internals | A server's error text is never shown; the status and what to do about it are. |

### What it speaks, and what it does not
MCP "Streamable HTTP", protocol 2025-03-26, JSON and event-stream replies, tools only. **Not supported:** stdio servers (that would start
programs on the ERP server), OAuth sign-in (a no-token or bearer-token server works), resources and prompts. Each call connects, runs and
disconnects. A service that needs OAuth can be reached through a small MCP server of your own that holds the login and gives the ERP a plain token.

### Who can use a connected tool
Everyone who may use the assistant: the administrator's per-tool choice is the gate. So connect only systems you would let every staff
member reach through the assistant.

---

## Settings (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `MCP_TOKEN_<NAME>` | — | The token of a connection whose token variable is `MCP_TOKEN_<NAME>` |
| `ASSISTANT_MCP_ALLOW_PRIVATE` | `0` | `1` = allow servers on a private network and plain http. Say so on purpose: it lifts the SSRF protection. |
| `ASSISTANT_MCP_TIMEOUT_SECONDS` | `15` | Time one operation (connect, list, call) may take |
| `ASSISTANT_MCP_MAX_BYTES` | `1000000` | Largest answer accepted from a server |
| `ASSISTANT_MCP_MAX_CONNECTORS` | `10` | Connections per company |
| `ASSISTANT_MCP_MAX_TOOLS` | `20` | Switched-on external tools per company |

The server side (part 1) has no extra settings: it uses the login and `JWT_ACCESS_HOURS`.

## Permissions and upgrading
- Managing connections: permission entity `assistant.connectors` (`view`, `create`, `edit`, `delete`; Refresh and tool choices need `edit`). Managers and company admins.
- On an existing database: `python manage.py migrate` (migration `assistant.0006`), then `python manage.py seed_access --reset` once so managers get the new permissions (company admins already have them).
- API: `GET/POST /assistant/connectors/`, `PATCH/DELETE …/{id}/`, `POST …/{id}/refresh/`, `PUT …/{id}/tools/` `{"modes": {"tool": "off|ask|read"}}`.

## Troubleshooting

| Message (on the External tools screen) | Meaning and fix |
|---|---|
| External tools are switched off | Turn on the feature in Settings › Features |
| The address must use https:// | Use an https address; plain http needs `ASSISTANT_MCP_ALLOW_PRIVATE=1` |
| That address is on a private network… | The server's address resolves to an internal address; use its public address or set `ASSISTANT_MCP_ALLOW_PRIVATE=1` if that is intended |
| The token variable must be a name like MCP_TOKEN_… | Use a name starting `MCP_TOKEN_`, capitals, digits and `_` |
| `NAME` is not set on the server | The variable is not in the server's environment: add it to `.env` and restart |
| The server refused the token | Wrong or expired token |
| The server has nothing at that address | Wrong path; check the address in the server's own documentation |
| Could not connect to the server / took too long | Server down, blocked, or slower than `ASSISTANT_MCP_TIMEOUT_SECONDS` |
| The server answer is not valid MCP / too large | The address is not an MCP endpoint, or the answer exceeds `ASSISTANT_MCP_MAX_BYTES` |
| At most 20 external tools… | Switch some off, or raise `ASSISTANT_MCP_MAX_TOOLS` knowing each costs tokens |

## Code map (`apps/ai/assistant/mcp/`)

```
mcp/
  protocol.py       protocol version and JSON-RPC error codes both sides share
  server.py         part 1: our tools offered out (read-only)
  client/           part 2
    safety.py         where it may connect (public https only; the checked address is the one used)
    transport.py      the small `Transport` interface and the HTTP one, with the limits
    client.py         the protocol on any transport: handshake, tools/list, tools/call, cleaning what a server sends
    errors.py         McpError
tools/remote.py     turns the saved connections into assistant tools (one query, no network when a session is built)
models.py           McpConnector: name, address, token variable name, the tools with the mode chosen for each
```

The two directions do not import each other, and the client imports nothing of the ERP's apps. **Another way to reach a server** (a local
process, a queue) is one more class with the `Transport` interface's single `send` method, given to `McpClient(transport=…)`: the protocol
code does not change.

## Tests
`python manage.py test apps.ai` runs without a key or a network. The server side is tested through its endpoint. The client is tested
against a **real local MCP server** (JSON and event-stream replies, session id, refused token, redirect, slow and oversized answers,
private addresses, hostile text), over an in-memory transport for the protocol itself, through the admin API, and in full chat flows
(a read tool runs; an ask-first tool waits and runs only the stored arguments; a rejected one is never called). **Not tested:** a real
third-party MCP server, and Claude Desktop / Claude Code against the server side. Expect small adjustments on the first real connection.
