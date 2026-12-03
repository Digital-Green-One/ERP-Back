"""
Limits that protect the AI bill, the server and the data, kept concrete (no guessing at what a message "means"):

- **Rate limit** per person: questions per minute and per day, set per company (feature `assistant.limits`, 0 = no limit),
  counted from the usage traces and checked BEFORE any model is called.
- **Tool results are data**, wrapped and flagged to the model (history.tool_result, prompt.py).
- **Hard caps that already exist**: question length (serializer), steps per question (ASSISTANT_MAX_STEPS), rows shown to the
  model per tool (tools/engine.py), analysis limits (sandbox/).
- **Analysis and search tools are read-only**; only the two change tools wait for approval (approvals.py).
"""
from datetime import timedelta

from django.utils import timezone

from apps.core.system.services import FeatureService

from .models import TurnTrace


class Blocked(Exception):
    """A guardrail refused this question; the message is shown to the user."""


def check_rate(user) -> None:
    """Raises Blocked when this person has asked too much (call inside the company's scope)."""
    limits = FeatureService.config('assistant.limits')
    now = timezone.now()
    questions = TurnTrace.objects.filter(user=user, kind=TurnTrace.QUESTION)
    for window, key, label in ((timedelta(minutes=1), 'per_minute', 'a minute'), (timedelta(days=1), 'per_day', 'a day')):
        cap = int(limits.get(key) or 0)
        if cap and questions.filter(created_at__gte=now - window).count() >= cap:
            raise Blocked(f"You have reached the assistant's limit of {cap} questions per {label.split()[-1]}. "
                          f"Please wait a little and try again.")
