from django.contrib import admin
from django.urls import path, include

# Routes are grouped by service (common/boundaries.py). Each service only owns its own prefixes, so a
# service lifted out later takes its block with it and a gateway routes by prefix.
urlpatterns = [
    path('admin/', admin.site.urls),

    # ── auth: /auth/*, companies, notifications, system (modules & features) ──
    path('api/v1/auth/', include('apps.core.audit.urls')),
    path('api/v1/auth/', include('apps.core.identity.urls')),
    path('api/v1/', include('apps.core.organizations.urls')),
    path('api/v1/', include('apps.core.notifications.urls')),
    path('api/v1/', include('apps.core.system.urls')),

    # ── finance ──
    path('api/v1/', include('apps.finance.payments.urls')),
    path('api/v1/', include('apps.finance.treasury.urls')),
    path('api/v1/', include('apps.finance.expenses.urls')),
    path('api/v1/', include('apps.finance.accounting.urls')),

    # ── hrm ──
    path('api/v1/', include('apps.people.hr.urls')),
    path('api/v1/', include('apps.people.payroll.urls')),

    # ── scm ──
    path('api/v1/', include('apps.scm.products.urls')),
    path('api/v1/', include('apps.scm.purchases.urls')),
    path('api/v1/', include('apps.commerce.sales.urls')),
    path('api/v1/', include('apps.scm.manufacturing.urls')),
    path('api/v1/', include('apps.scm.warehouse.urls')),
    path('api/v1/portal/', include('apps.commerce.portal.urls')),

    # ── reporting ──
    path('api/v1/', include('apps.reporting.reports.urls')),

    # ── ai ──
    path('api/v1/assistant/', include('apps.ai.assistant.urls')),
]
