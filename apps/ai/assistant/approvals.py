"""Deciding the changes the assistant proposed. Approving runs the STORED arguments (never what the browser sends)
through the ERP API as the user; rejecting records it. Either way the call gets its tool result, so the conversation
stays valid for the model API."""
from datetime import datetime, timezone as dt_timezone

from . import tools as toolbox
from .history import tool_result
from .models import PendingAction
from .prompt import REJECTED
from .session import Session
from .tools.remote import server_of


def recorded(action: PendingAction) -> dict:
    """The result block of an action that was decided before (an interrupted resume): what was stored is reused."""
    executed = action.status in (PendingAction.APPROVED, PendingAction.FAILED)
    return tool_result(action.tool_use_id, action.result, action.status != PendingAction.APPROVED,
                       server_of(action.name) if executed else '')


def decide_one(action: PendingAction, approved: bool, session: Session, gateway) -> dict:
    """Decides one pending action, saves its outcome, and returns the tool_result block for the model."""
    source = ''
    if not approved:
        action.status, action.result = PendingAction.REJECTED, REJECTED
        text, is_error = REJECTED, True
    else:
        tool = session.tools.get(action.name)     # still offered? (a module may have been switched off meanwhile)
        if tool is None:
            text, is_error = '{"error": "This action is no longer available."}', True
        else:
            text, is_error = toolbox.execute(tool, action.args, gateway, session.context)
            source = tool.remote
        action.status = PendingAction.FAILED if is_error else PendingAction.APPROVED
        action.result = text[:4000]
    action.decided_at = datetime.now(dt_timezone.utc)
    action.save(update_fields=['status', 'result', 'decided_at', 'updated_at'])
    return tool_result(action.tool_use_id, text, is_error, source)


def decide_batch(actions: list[PendingAction], approved: bool, session: Session, gateway) -> list[dict]:
    """The same decision for every action of a batch (decided ones keep their stored result)."""
    return [recorded(a) if a.status != PendingAction.PENDING else decide_one(a, approved, session, gateway) for a in actions]
