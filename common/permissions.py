"""
API permission classes.

Staff APIs use AccessPermission (the default for every view): the request needs one permission
code, '<view.permission_entity>.<action>' (see apps/core/system/access.py for how the action is
worked out), and the user must hold it (apps/core/accounts/access.py: user → role → groups → codes).
Admin users may do everything.

`role_access` / `action_role_access` on a view no longer decide anything at run time: they are the
defaults the built-in groups were made from (seed_access). ANY_EMPLOYEE there means "the Everyone group".
"""
from rest_framework.permissions import BasePermission

from apps.core.accounts.access import has_perm, is_admin, is_staff_user  # noqa: F401  (re-exported)
from apps.core.system.access import required_permission

ANY_EMPLOYEE = '*'


def role_name(user):
    role = getattr(user, 'role', None)
    return role.name if role else None


class IsAdmin(BasePermission):
    message = 'Only admin users can do this.'

    def has_permission(self, request, view):
        return is_admin(request.user)


class IsPlatformAdmin(BasePermission):
    """Platform admins (superusers): run the platform — create and switch off organizations."""
    message = 'Only platform admins can do this.'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)


class IsStaff(BasePermission):
    message = 'Only staff accounts can use this endpoint.'

    def has_permission(self, request, view):
        return is_staff_user(request.user)


class IsCustomer(BasePermission):
    message = 'Only customer accounts can use this endpoint.'

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and user.is_authenticated
            and user.user_type == 'customer'
            and user.customer_profile is not None
        )


class IsVendor(BasePermission):
    message = 'Only vendor accounts can use this endpoint.'

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and user.is_authenticated
            and user.user_type == 'vendor'
            and user.vendor_profile is not None
        )


class AccessPermission(IsStaff):
    """
    Default permission for all internal APIs.

    - Customers and vendors are rejected (they use /portal/ endpoints).
    - Admin users may do everything.
    - Otherwise the user needs the code this request maps to, e.g. 'sales.orders.confirm'.
    - Views with permission_entity = None are open to every staff member (their own data).
    """

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        code = required_permission(view, request.method)
        if code is None or has_perm(request.user, code):
            return True
        self.message = f"You do not have the '{code}' permission."
        return False
