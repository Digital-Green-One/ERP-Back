import os
from pathlib import Path
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv('DJANGO_SECRET_KEY')
DEBUG = os.getenv('DJANGO_DEBUG', 'False') == 'True'

ALLOWED_HOSTS = [h.strip() for h in os.getenv('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()]

# Set CORS_ALLOWED_ORIGINS="https://app.example.com" in production.
# When it is not set, every origin is allowed (old behaviour, fine for local development).
CORS_ALLOWED_ORIGINS = [o.strip() for o in os.getenv('CORS_ALLOWED_ORIGINS', '').split(',') if o.strip()]
CORS_ALLOW_ALL_ORIGINS = not CORS_ALLOWED_ORIGINS
CORS_ALLOW_HEADERS = [
    'accept', 'authorization', 'content-type', 'origin', 'user-agent',
    'x-csrftoken', 'x-requested-with', 'x-machine-key',
    'x-organization',   # a company's public portal pages (sign-up), see apps/core/organizations/middleware.py
]

# ── Apps ──
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third party
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'django_filters',
    'corsheaders',

    # Our apps, grouped by SERVICE (see common/boundaries.py and docs/MODULARITY.md); app labels stay the short names.
    # auth: identity, companies, access, audit, notifications, module & feature switches
    'apps.core.organizations',
    'apps.core.identity',
    'apps.core.audit',
    'apps.core.notifications',
    'apps.core.system',
    # finance: payments, money accounts, cash & bank, expenses, general ledger
    'apps.finance.payments',
    'apps.finance.expenses',
    'apps.finance.accounting',
    # hrm: employees, attendance, leave, payroll
    'apps.people.hr',
    'apps.people.payroll',
    # scm: stock, purchasing, manufacturing, selling, due collection, customer / vendor portal
    'apps.scm.products',
    'apps.scm.purchases',
    'apps.scm.manufacturing',
    'apps.scm.warehouse',
    'apps.commerce.sales',
    'apps.commerce.portal',
    # reporting: dashboard and reports across the services
    'apps.reporting.reports',
    # ai: the assistant (talks to the other services only through their REST API)
    'apps.ai.assistant',
    'common',
]

AUTH_USER_MODEL = 'identity.User'

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    # Which organization the request is for (from the login token); every query is filtered to it
    'apps.core.organizations.middleware.TenantMiddleware',
    # Logs every write request of employees, customers and vendors
    'apps.core.audit.middleware.AuditLogMiddleware',
    # API calls to a module that is turned off get 403 (see apps/core/system)
    'apps.core.system.middleware.ModuleGateMiddleware',
]

ROOT_URLCONF = 'config.urls'

WSGI_APPLICATION = 'config.wsgi.application'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# Database: PostgreSQL when its settings are present in the environment / .env (any of DB_NAME,
# DB_USER, DB_PASSWORD, DB_HOST), otherwise the local SQLite file. PostgreSQL is recommended for
# production (real row locking for stock and document numbers). To force one regardless, set
# DB_ENGINE=postgres or DB_ENGINE=sqlite.
_db_engine = os.getenv('DB_ENGINE', '').strip().lower()
_postgres_configured = any(os.getenv(k, '').strip() for k in ('DB_NAME', 'DB_USER', 'DB_PASSWORD', 'DB_HOST'))
if _db_engine in ('postgres', 'postgresql') or (not _db_engine and _postgres_configured):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME', 'erp_db'),
            'USER': os.getenv('DB_USER', 'erp_user'),
            'PASSWORD': os.getenv('DB_PASSWORD'),
            'HOST': os.getenv('DB_HOST', 'localhost'),
            'PORT': os.getenv('DB_PORT', '5432'),
            'ATOMIC_REQUESTS': True,
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': os.getenv('SQLITE_PATH', str(BASE_DIR / 'db.sqlite3')),
            'ATOMIC_REQUESTS': True,
        }
    }

TIME_ZONE = os.getenv('TIME_ZONE', 'Asia/Dhaka')

# Customers created automatically at checkout (unknown phone) must pay in full
# until staff give them a credit limit. Set to True to allow due for them right away.
# Default of the feature 'sales.auto_customer_due'; admins can change it at /api/v1/system/features/.
AUTO_CUSTOMER_ALLOW_DUE = os.getenv('AUTO_CUSTOMER_ALLOW_DUE', 'False') == 'True'
USE_TZ = True

# ── REST Framework ──
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'apps.core.organizations.authentication.TenantJWTAuthentication',
    ],
    # Employees only, checked against each view's role_access. Customer / vendor logins
    # use the /api/v1/portal/ endpoints.
    'DEFAULT_PERMISSION_CLASSES': [
        'common.permissions.AccessPermission',
    ],
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_PAGINATION_CLASS': 'common.pagination.StandardPagination',
    'PAGE_SIZE': 20,
    'EXCEPTION_HANDLER': 'common.exceptions.custom_exception_handler',
    'DEFAULT_THROTTLE_CLASSES': ['rest_framework.throttling.ScopedRateThrottle'],
    'DEFAULT_THROTTLE_RATES': {'auth': os.getenv('AUTH_THROTTLE_RATE', '20/min')},
}

# ── JWT ──
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=int(os.getenv('JWT_ACCESS_HOURS', '12'))),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=int(os.getenv('JWT_REFRESH_DAYS', '7'))),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
}

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ── AI assistant (apps/ai, docs/AI_ASSISTANT.md) ──
# The key stays on the server; without it the Assistant page says it is not set up. Everything else works as usual.
ASSISTANT_PROVIDER = os.getenv('ASSISTANT_PROVIDER', 'anthropic')                 # see apps/ai/assistant/llm/
ANTHROPIC_API_KEY = os.getenv('ANTHROPIC_API_KEY', '')
ASSISTANT_MODEL = os.getenv('ASSISTANT_MODEL', '')        # the provider's own model name; empty = Claude Sonnet for anthropic
# Other model providers (apps/ai/assistant/llm/openai_compat.py): ASSISTANT_PROVIDER = openrouter | google | openai | groq | ollama |
# openai_compatible. Each needs its key (not ollama) and ASSISTANT_MODEL; a *_BASE_URL overrides the endpoint (a proxy, a region).
OPENROUTER_API_KEY = os.getenv('OPENROUTER_API_KEY', '')
OPENROUTER_BASE_URL = os.getenv('OPENROUTER_BASE_URL', '')
GOOGLE_API_KEY = os.getenv('GOOGLE_API_KEY', '')
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', '')
GOOGLE_BASE_URL = os.getenv('GOOGLE_BASE_URL', '')
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY', '')
OPENAI_BASE_URL = os.getenv('OPENAI_BASE_URL', '')
GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
GROQ_BASE_URL = os.getenv('GROQ_BASE_URL', '')
OLLAMA_BASE_URL = os.getenv('OLLAMA_BASE_URL', '')        # default http://127.0.0.1:11434/v1
ASSISTANT_BASE_URL = os.getenv('ASSISTANT_BASE_URL', '')  # for ASSISTANT_PROVIDER=openai_compatible
ASSISTANT_API_KEY = os.getenv('ASSISTANT_API_KEY', '')    # ... and its key, if it wants one
ASSISTANT_STREAM_USAGE = os.getenv('ASSISTANT_STREAM_USAGE', '1') == '1'   # ask for token counts; set 0 if a server rejects it
ASSISTANT_LANGCHAIN_MODEL = os.getenv('ASSISTANT_LANGCHAIN_MODEL', '')                 # for ASSISTANT_PROVIDER=langchain
ASSISTANT_MAX_TOKENS = int(os.getenv('ASSISTANT_MAX_TOKENS', '2048'))        # per model answer
ASSISTANT_MAX_STEPS = int(os.getenv('ASSISTANT_MAX_STEPS', '8'))             # tool rounds in one question
ASSISTANT_HISTORY_MESSAGES = int(os.getenv('ASSISTANT_HISTORY_MESSAGES', '40'))   # messages resent to the model
ASSISTANT_TIMEOUT_SECONDS = float(os.getenv('ASSISTANT_TIMEOUT_SECONDS', '60'))
# Analysis sandbox (apps/ai/assistant/sandbox): SQL / Python over data the user may see, run in bubblewrap.
ASSISTANT_SANDBOX = os.getenv('ASSISTANT_SANDBOX', 'auto')                       # auto | bwrap | off
ASSISTANT_SANDBOX_PYTHON = os.getenv('ASSISTANT_SANDBOX_PYTHON', '/usr/bin/python3')   # the system Python (standard library)
ASSISTANT_SANDBOX_TIMEOUT_SECONDS = float(os.getenv('ASSISTANT_SANDBOX_TIMEOUT_SECONDS', '10'))
ASSISTANT_SANDBOX_MEMORY_MB = int(os.getenv('ASSISTANT_SANDBOX_MEMORY_MB', '512'))
ASSISTANT_ANALYSIS_MAX_ROWS = int(os.getenv('ASSISTANT_ANALYSIS_MAX_ROWS', '5000'))     # rows loaded per source
# Connections to other MCP servers (apps/ai/assistant/mcp/client/)
ASSISTANT_MCP_ALLOW_PRIVATE = os.getenv('ASSISTANT_MCP_ALLOW_PRIVATE', '0') == '1'   # 1 = private-network addresses and plain http allowed
ASSISTANT_MCP_TIMEOUT_SECONDS = float(os.getenv('ASSISTANT_MCP_TIMEOUT_SECONDS', '15'))   # for one whole operation
ASSISTANT_MCP_MAX_BYTES = int(os.getenv('ASSISTANT_MCP_MAX_BYTES', '1000000'))        # largest answer accepted
ASSISTANT_MCP_MAX_CONNECTORS = int(os.getenv('ASSISTANT_MCP_MAX_CONNECTORS', '10'))   # per company
ASSISTANT_MCP_MAX_TOOLS = int(os.getenv('ASSISTANT_MCP_MAX_TOOLS', '20'))             # remote tools switched on, per company
ASSISTANT_KNOWLEDGE_MAX_DOCUMENTS = int(os.getenv('ASSISTANT_KNOWLEDGE_MAX_DOCUMENTS', '100'))   # per company

# Where each service lives, for a frontend / gateway to route by (see /api/v1/system/manifest/ → services).
# Empty = same host as this API, which is how the single deployable runs today; set one when a service moves
# out (docs/MODULARITY.md). 'ai' is the assistant (apps/ai).
SERVICE_URLS = {name: os.getenv(f'ERP_{name.upper()}_URL', '').rstrip('/')
                for name in ('auth', 'finance', 'hrm', 'scm', 'reporting', 'ai')}

# tests work inside the first organization (common/testing.py)
TEST_RUNNER = 'common.testing.TenantTestRunner'
# ── Log retention (see apps/core/audit/log_retention.py; `python manage.py prune_logs` daily) ──
AUDIT_LOG_KEEP_DAYS = int(os.getenv('AUDIT_LOG_KEEP_DAYS', '180'))     # every API call / login
CHANGE_LOG_KEEP_DAYS = int(os.getenv('CHANGE_LOG_KEEP_DAYS', '730'))   # old → new on major records
