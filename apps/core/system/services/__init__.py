"""
Which modules and features are on, and the only place that changes it.

    from apps.core.system.services import feature_enabled, feature_config, module_enabled

    if feature_enabled('hr.weekly_off'):
        days = feature_config('hr.weekly_off')['days']

A module that is off is hidden from users: its API answers 403 (see middleware.py), its reports
leave the catalog and the frontend hides its screens. Its code and data stay, and other modules
can still call its services, so turning it back on loses nothing.

Above the company's own switches, platform admins decide what each company may have at all
(availability.py): what is taken away is off, and its admin neither sees it nor can turn it on.
"""

from .availability import AvailabilityService, is_platform_admin, module_available
from .module import module_enabled, ModuleService
from .feature import feature_config, feature_enabled, FeatureService
from .report import can_open_report, report_catalog
