from common.commands import OrganizationCommand
from common.tenancy import current_organization
from apps.core.accounts.models import User
from apps.core.accounts.starter import install

# demo logins (change the passwords in production): the platform admin, the owner (company admin), then
# its manager, seller, HR officer and accountant
# email, first name, last name, phone, user type, role, password, platform admin?
USERS = [
    ('admin@erp.com', 'System', 'Admin', '01700000001', 'admin', None, 'admin123456', True),
    ('owner@erp.com', 'মোঃ শহিদুল', 'ইসলাম', '01711412435', 'admin', None, 'owner123456', False),
    ('manager@erp.com', 'মোঃ শাহাদৎ', 'হোসেন', '01700851712', 'general', 'manager', 'manager123456', False),
    ('sales@erp.com', 'রাসেল', 'আহমেদ', '01700000002', 'general', 'sales', 'sales123456', False),
    ('hr@erp.com', 'Nusrat', 'Jahan', '01700000003', 'general', 'hr', 'hr123456', False),
    ('accountant@erp.com', 'Jamal', 'Mia', '01700000004', 'general', 'accountant', 'accountant123456', False),
]


class Command(OrganizationCommand):
    help = 'Seed the roles and access groups, and the demo logins, in an organization'

    def handle(self, *args, **options):
        org = current_organization()
        self.stdout.write(f'Seeding accounts in {org.name}...')
        roles = install()

        # the shop only needs the roles its people have: drop the other starter roles (and their own groups)
        used = {role for *_, role, _, _ in USERS if role}
        for name, role in list(roles.items()):
            if name in used or role.memberships.exists():
                continue
            groups = list(role.groups.all())
            role.delete()
            del roles[name]
            for group in groups:
                if not group.roles.exists() and not group.for_everyone:
                    group.delete()
        self.stdout.write(f'  Roles: {", ".join(roles)}')

        for email, first, last, phone, user_type, role, password, platform_admin in USERS:
            user = User.objects.filter(email=email).first()
            status = 'EXISTS'
            if user is None:
                user = User.objects.create_user(
                    email=email, password=password, first_name=first, last_name=last, phone=phone,
                    is_superuser=platform_admin, is_staff=platform_admin,
                )
                status = 'CREATED'
            if user.membership_in(org.id) is None:
                user.join(org, user_type, roles.get(role))
                status += ', joined'
            self.stdout.write(f'  User: {email} ({role or user_type}) [{status}]')

        self.stdout.write(self.style.SUCCESS('Accounts seeded successfully!'))
