from ..models import MoneyAccount


class MoneyAccountService:

    @staticmethod
    def resolve(method, warehouse_id=None):
        """
        The account a payment by `method` lands in:
        this shop's account of that type → the default one → the only one. None if nothing fits.
        """
        account_type = MoneyAccount.METHOD_TYPES.get(method)
        if account_type is None:
            return None
        accounts = list(MoneyAccount.objects.filter(type=account_type, is_active=True))
        if warehouse_id:
            for account in accounts:
                if account.warehouse_id == warehouse_id:
                    return account
        company_wide = [a for a in accounts if a.warehouse_id is None]
        for account in company_wide:
            if account.is_default:
                return account
        for account in accounts:
            if account.is_default:
                return account
        return accounts[0] if len(accounts) == 1 else None
