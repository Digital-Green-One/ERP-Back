"""Reports: any report of the report catalog, by slug. Offered when the user may open at least one."""
from ..context import SessionContext
from ..gateway import GatewayError
from .engine import DATE_FROM, DATE_TO, ID, P, Tool


# the ERP answers 400 without both dates for these; the others default to the last 30 days themselves
_PERIOD_REQUIRED = {'expenses'}


def _report(gateway, args, ctx: SessionContext):
    """Any report of the ERP's report catalog: its real path and filters come from the catalog, not from a list here."""
    slug = args.get('report', '')
    entry = ctx.report(slug)
    if entry is None:
        raise GatewayError(f"Unknown or not permitted report '{slug}'. Available: {', '.join(sorted(ctx.report_slugs))}")
    params = {k: args.get(k) for k in ('date_from', 'date_to', 'month', 'group_by')}
    # one report names its shop filter `warehouse_id`, the others `warehouse`
    shop = 'warehouse_id' if 'warehouse_id' in (entry.get('filters') or []) else 'warehouse'
    params[shop] = args.get('warehouse_id')
    if slug in _PERIOD_REQUIRED and not (params['date_from'] or params['date_to']):
        from datetime import date, timedelta

        end = date.fromisoformat(ctx.today())
        params['date_from'], params['date_to'] = (end - timedelta(days=29)).isoformat(), end.isoformat()
    return gateway.get(entry['path'], params)


def _has_reports(user, ctx, module_states):
    return bool(ctx.reports)


TOOLS = (
    Tool('get_report', 'Fetch a business report by its slug. The session context lists the slugs this user may open and '
                       'the filters / group_by each supports. Dates are YYYY-MM-DD; `month` is YYYY-MM (HR and payroll '
                       'reports); omit dates for the last 30 days. Totals and trends come from here, not from lists.',
         '', (P('report', 'Report slug from the session context', required=True),
              DATE_FROM, DATE_TO, P('month', 'YYYY-MM, for monthly reports'),
              P('group_by', 'How to group, if the report allows it'),
              ID('warehouse_id', 'Only this shop')), run=_report, available=_has_reports),
)
