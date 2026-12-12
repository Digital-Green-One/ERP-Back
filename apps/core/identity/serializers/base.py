def linked_profile(user):
    """Customer / supplier record linked to a portal login (in the current organization)."""
    c = user.customer_profile
    if c is not None:
        return {'customer_id': str(c.id), 'customer_code': c.customer_code, 'name': c.name, 'type': c.type}
    s = user.vendor_profile
    if s is not None:
        return {'supplier_id': str(s.id), 'supplier_code': s.supplier_code, 'company_name': s.company_name}
    return None
