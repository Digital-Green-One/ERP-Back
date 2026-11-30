import json

from rest_framework.utils.encoders import JSONEncoder

MAX_RESPONSE_CHARS = 20_000   # longer answers are cut down to a preview

SENSITIVE_KEYS = ('password', 'token', 'refresh', 'access', 'secret')


def client_ip(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def scrub(data):
    """Drop passwords/tokens before anything is written to the audit log."""
    if isinstance(data, dict):
        return {
            k: ('***' if any(s in k.lower() for s in SENSITIVE_KEYS) else scrub(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [scrub(v) for v in data]
    return data


def response_snapshot(data):
    """
    The API's answer as plain JSON for the log: secrets hidden, long answers shortened.
    Returns None when there is no body (e.g. 204 No Content).
    """
    if data is None:
        return None
    try:
        text = json.dumps(data, cls=JSONEncoder)
    except (TypeError, ValueError):
        return {'_unreadable': True}
    if len(text) > MAX_RESPONSE_CHARS:
        # keep the important bits of a big answer, not the whole list
        if isinstance(data, dict):
            small = {k: v for k, v in json.loads(text).items() if not isinstance(v, (list, dict))}
            return scrub({**small, '_truncated': True, '_size': len(text)})
        return {'_truncated': True, '_size': len(text), 'preview': text[:2000]}
    return scrub(json.loads(text))


def log_action(user, action, entity_type='', entity_id='', old_values=None,
               new_values=None, request=None, status_code=None, response_data=None):
    from .models import AuditLog

    user = user if (user is not None and getattr(user, 'is_authenticated', False)) else None
    entry = AuditLog(
        user=user,
        user_type=getattr(user, 'user_type', '') if user else '',
        action=action[:20],
        entity_type=entity_type[:100],
        entity_id=str(entity_id or '')[:100],
        old_values=scrub(old_values),
        new_values=scrub(new_values),
        response_data=response_snapshot(response_data),
        status_code=status_code,
    )
    if request is not None:
        entry.ip_address = client_ip(request)
        entry.user_agent = request.META.get('HTTP_USER_AGENT', '')[:300]
        entry.method = request.method
        entry.path = request.path[:300]
    entry.save()
    return entry


def parse_json_body(raw, content_type):
    if not raw or 'application/json' not in (content_type or ''):
        return None
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
