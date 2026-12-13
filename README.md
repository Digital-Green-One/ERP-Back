# ERP: SCM, Sales & Purchasing, HRM, Payroll and Accounting (unified backend)

Django REST API for a business group that buys, makes, stocks and sells goods, runs its people and payroll, and
keeps books. One codebase, SQLite by default (PostgreSQL in production), **multi-company** (many companies of one
group in one installation) and built as a **modular monolith** that can later be split into services:
auth, scm, hrm, finance, reporting, ai. See [`docs/MODULARITY.md`](docs/MODULARITY.md).

- **Stack:** Django 5.2 LTS, Django REST Framework, SimpleJWT, django-filter, SQLite (dev) / PostgreSQL (prod), Anthropic SDK (assistant)
- **API base:** `/api/v1/` · **Admin:** `/admin/` · **Admin reports:** `/admin/reports/`
- **Frontend:** `../frontend` (Next.js, port 3008) talks to this API on port 8003 in development
- **No POS:** selling is done with sales orders (with an optional payment taken on the spot) and due collection

| Service | Modules |
|---------|---------|
| **auth** | organizations (companies), identity (users, roles, access groups), audit, notifications, system (module & feature switches) |
| **scm** | products & stock, purchases, manufacturing, warehouse, sales, due collection, customer / vendor portal |
| **hrm** | HR (employees, attendance, leave), payroll (salary structures, runs, advances) |
| **finance** | payments, money accounts, cash & bank, expenses, accounting (general ledger, trial balance, P&L, balance sheet) |
| **reporting** | dashboard and reports |
| **ai** | the AI assistant: ask questions about the company's data, propose changes for approval ([`docs/AI_ASSISTANT.md`](docs/AI_ASSISTANT.md)); speaks MCP as a server and as a client ([`docs/MCP.md`](docs/MCP.md)) |

Docs: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/END_TO_END_FLOW.md`](docs/END_TO_END_FLOW.md) ·
[`docs/MONEY_FLOW.md`](docs/MONEY_FLOW.md) · [`docs/CUSTOMER_RETURNS.md`](docs/CUSTOMER_RETURNS.md) ·
[`docs/COLLECTION.md`](docs/COLLECTION.md) · [`docs/HRM_FLOW.md`](docs/HRM_FLOW.md) ·
[`docs/MODULARITY.md`](docs/MODULARITY.md) · [`docs/AI_ASSISTANT.md`](docs/AI_ASSISTANT.md) · [`docs/MCP.md`](docs/MCP.md) · example requests in [`api_tests/`](api_tests/README.md)

---

## Quick start (3 commands)

```bash
# 1. set up: virtual environment, packages, settings file
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && cp .env.example .env

# 2. create the database (SQLite file + first company) and fill it with a demo company
python manage.py migrate && python manage.py seed_all

# 3. start the API on http://127.0.0.1:8003
python manage.py runserver 8003
```

Log in with the **email as the username** (the frontend login page, or `POST /api/v1/auth/login/`):

| Who | Email (username) | Password |
|-----|-------|----------|
| platform admin (all companies) | admin@erp.com | admin123456 |
| company admin (owner) | owner@erp.com | owner123456 |
| manager | manager@erp.com | manager123456 |
| sales | sales@erp.com | sales123456 |
| hr | hr@erp.com | hr123456 |
| accountant | accountant@erp.com | accountant123456 |

`seed_all` makes the demo company: logins, stock, purchases, sales, employees, payroll and books. The passwords are
for trying it out only: change them (or do not run `seed_all`) in production. In `.env`, change `DJANGO_SECRET_KEY`
from the placeholder before using the app for real. Open `http://127.0.0.1:8003/admin/` for the Django admin
(platform admin login).

Without demo data, install only what a company starts with (roles and access groups, chart of accounts,
cash / bank / wallet accounts, expense categories, HR and salary setup), then make a platform admin:

```bash
python manage.py install_starter
python manage.py createsuperuser
```

Docker: `docker compose up -d` (migrates on start, gunicorn on port 8003, SQLite in a volume). A new database has the
first company but no roles, chart of accounts or leave types: run
`docker compose exec web python manage.py install_starter` once (or `seed_all` for the demo).

> **Python version:** Django 5.2 LTS supports Python 3.10–3.14 (security fixes until April 2028). The Dockerfile and CI
> use 3.11.

## Upgrading a database from the old app labels

The auth service's apps were called `accounts` and `tenancy` and are now `identity` and `organizations`, like the
Organization Management backend. A database created before that must be moved once, **before** `migrate`:

```bash
python manage.py relabel_core_apps     # renames 8 tables, the migration history, content types and audit labels
python manage.py migrate
```

It is safe to run again (it then does nothing), a new database never needs it, and `docker compose` runs it for you
(`entrypoint.sh`). Back up a database you care about first. To go back, restore that backup and the previous code.
`migrate` on an old database without this step is refused, so it cannot create empty new tables beside the old ones.
Not tested on PostgreSQL yet: the command uses plain `ALTER TABLE ... RENAME`, which PostgreSQL supports.

## Configuration

All settings come from `.env`:

| Variable | Default | Purpose |
|----------|---------|---------|
| `DJANGO_SECRET_KEY` | — (required) | Signing key. Changing it invalidates all JWTs. |
| `DJANGO_DEBUG` | `False` | `True` for development |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma separated |
| `CORS_ALLOWED_ORIGINS` | *(empty = allow all)* | Set your frontend URL in production |
| `DB_ENGINE` | auto | empty = PostgreSQL if any of `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` is set, else SQLite; set `postgres` or `sqlite` to force one |
| `SQLITE_PATH` | `db.sqlite3` | SQLite file location |
| `TIME_ZONE` | `Asia/Dhaka` | Decides which day a sale, attendance record or payment belongs to |
| `JWT_ACCESS_HOURS` / `JWT_REFRESH_DAYS` | `12` / `7` | Token lifetimes |
| `AUTH_THROTTLE_RATE` | `20/min` | Login rate limit |
| `AUTO_CUSTOMER_ALLOW_DUE` | `False` | Let customers auto-created on a sales order buy on due before a credit limit is set |
| `ASSISTANT_PROVIDER` + the provider's key (`ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`, `GOOGLE_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `OLLAMA_BASE_URL`, …) | `anthropic` | Which model service the AI assistant uses (Claude, OpenRouter, Gemini, OpenAI, Groq, a local Ollama or any OpenAI-style server). Not set up = the Assistant page says so; nothing else is affected. Also `ASSISTANT_PROVIDER`, `ASSISTANT_MODEL`, `ASSISTANT_MAX_STEPS`, `ASSISTANT_SANDBOX` (needs `bubblewrap` for analysis), and more: see [`docs/AI_ASSISTANT.md`](docs/AI_ASSISTANT.md) |
| `ERP_<SERVICE>_URL` | *(empty = same host)* | Where a service lives once split out (`AUTH`, `FINANCE`, `HRM`, `SCM`, `REPORTING`, `AI`) |

Per-company configuration (which modules and features are on, and their settings) is not in `.env`: it lives in the
database and is changed in the app, see [Dynamic configuration](docs/MODULARITY.md#dynamic-configuration).
SQLite is fine for development and small installations; document numbers use row locks, which SQLite cannot do, so use
PostgreSQL when several people write at the same time.

## Companies and logins

One installation runs the companies of one business group. The platform admin (superuser) creates each company, can
switch into any of them, and decides which modules each may have. Every company always has at least one active admin.
Users sign in once and switch between the companies they belong to; customers and vendors use the portal.

## Tests and checks

```bash
python manage.py test            # whole suite (includes the service-boundary tests)
python manage.py check
python manage.py makemigrations --check --dry-run
```

## Project structure

```
config/            settings.py, urls.py (routes grouped by service)
common/            shared kernel: tenant base model, events, sequences, boundaries (service map), test helpers
apps/core/         auth service: organizations, identity, audit, notifications, system
apps/finance/      finance service: payments, treasury, expenses, accounting
apps/people/       hrm service: hr, payroll
apps/scm/          scm service: products, purchases, manufacturing, warehouse
apps/commerce/     scm service: sales (with due collection), portal
apps/reporting/    reporting service: dashboard and reports
docs/  api_tests/  documentation and example HTTP requests
```
