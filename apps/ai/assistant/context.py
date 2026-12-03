"""What the assistant knows about the session it serves: the company, the user, what is switched on.

ERP_UNIFIED is multi-company and configurable per company: a company can turn modules off and a role may open only some
reports. So the assistant must not assume "stock, sales, purchasing". This is read in-process from the same registries
the manifest endpoint uses (module switches, report catalog), under the company of the request, and turned into a
short block of text for the model's prompt. The pure part (`SessionContext`) has no database or model in it.
"""
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apps.core.accounts.access import is_admin
from apps.core.system import registry
from apps.core.system.services import FeatureService, ModuleService, is_platform_admin, report_catalog
from common.tenancy import current_organization

from .models import KnowledgeDocument

# modules that are not part of "what the company does": never listed to the model
HIDDEN_DOMAINS = ('core', 'ai')


@dataclass(frozen=True)
class SessionContext:
    company: str = ''
    user_name: str = ''
    role: str = ''
    is_admin: bool = False
    currency: str = 'BDT'
    currency_symbol: str = '৳'
    timezone: str = 'Asia/Dhaka'
    modules_on: tuple[str, ...] = ()
    modules_off: tuple[str, ...] = ()
    reports: tuple[dict, ...] = field(default=())    # [{slug, title, path, filters, group_by}] this user may open
    allow_changes: bool = True                        # feature assistant.allow_changes of the company
    tools: tuple[str, ...] = ()                       # names of the tools offered to this user (set by session.py)
    has_knowledge: bool = False                       # the documents feature is on and there are documents to search

    @property
    def report_slugs(self) -> frozenset[str]:
        return frozenset(r['slug'] for r in self.reports)

    def report(self, slug: str) -> dict | None:
        return next((r for r in self.reports if r['slug'] == slug), None)

    def today(self) -> str:
        try:
            return datetime.now(ZoneInfo(self.timezone)).date().isoformat()
        except ZoneInfoNotFoundError:
            return datetime.now().date().isoformat()

    def render(self) -> str:
        """The text appended to the system prompt of every model call."""
        lines = ['Session context (from the ERP, authoritative):']
        if self.company:
            lines.append(f"- Company: {self.company}. Today is {self.today()} ({self.timezone}).")
        lines.append(f"- Currency: {self.currency_symbol} ({self.currency}). Quote amounts with it and never convert.")
        role = 'company administrator' if self.is_admin else (self.role or 'staff')
        lines.append(f"- You are talking to {self.user_name or 'the user'}, {role}. You act with their permissions only.")
        lines.append(f"- Modules switched on for this company: {', '.join(self.modules_on) or 'none'}.")
        if self.modules_off:
            lines.append(f"- Switched OFF (their data is not available; say so instead of guessing): "
                         f"{', '.join(self.modules_off)}.")
        if self.reports:
            lines.append('- Reports this user may open (use get_report with one of these slugs): '
                         + '; '.join(_describe(r) for r in self.reports) + '.')
        else:
            lines.append('- This user may not open any report.')
        if not self.allow_changes:
            lines.append('- Changes are switched off for this company: you can only answer questions.')
        if self.has_knowledge:
            lines.append('- Company documents (policies, procedures) are available: use search_knowledge for "how do we ..." '
                         'questions, and name the document you used.')
        lines.append('- Reply in the language the user writes in (Bangla or English). Keep names, codes and numbers '
                     'exactly as the ERP returns them.')
        return '\n'.join(lines)


def _describe(report: dict) -> str:
    extras = []
    if report.get('filters'):
        extras.append('filters: ' + '/'.join(report['filters']))
    if report.get('group_by'):
        extras.append('group_by: ' + '/'.join(report['group_by']))
    return report['slug'] + (f" ({'; '.join(extras)})" if extras else '')


def build_context(user, states: dict | None = None) -> SessionContext:
    """The context of `user` in the company being worked for (call inside the company's scope)."""
    org = current_organization()
    if states is None:
        states = ModuleService.enabled_map(as_platform_admin=is_platform_admin(user))
    modules = [m for m in registry.modules().values() if m.domain not in HIDDEN_DOMAINS]
    values = {
        'company': org.name if org else '',
        'user_name': user.full_name or user.email,
        'role': user.role.name if getattr(user, 'role', None) else '',
        'is_admin': is_admin(user),
        'modules_on': tuple(m.key for m in modules if states.get(m.key)),
        'modules_off': tuple(m.key for m in modules if not states.get(m.key)),
        'reports': tuple({k: r.get(k) for k in ('slug', 'title', 'path', 'filters', 'group_by')}
                         for r in report_catalog(user, states)),
        'allow_changes': FeatureService.is_enabled('assistant.allow_changes'),
        'has_knowledge': FeatureService.is_enabled('assistant.knowledge') and KnowledgeDocument.objects.exists(),
    }
    if org:
        values.update(currency=org.currency, currency_symbol=org.currency_symbol, timezone=org.timezone)
    return SessionContext(**values)
