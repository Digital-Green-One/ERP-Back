def _user(user):
    return user if getattr(user, 'is_authenticated', False) else None
