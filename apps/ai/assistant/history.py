"""The conversation as message blocks: what is sent back to the model, and what the screen shows.

Stored messages are the model API's own format (a message is a role and a list of content blocks: text, tool_use,
tool_result), so the saved history can be sent back as it is. Nothing here touches the database.
"""
from django.conf import settings

OLD_RESULT_CHARS = 3000        # tool results older than the last few messages are cut to this length when resent
KEEP_RECENT = 4


DATA_OPEN, DATA_CLOSE = '<erp_data>', '</erp_data>'


def _wrap(text: str, tag: str, attrs: str = '') -> str:
    """`text` inside <tag>…</tag>, with any closing tag it contains defanged so it cannot end the wrapper early."""
    return f"<{tag}{attrs}>\n{text.replace(f'</{tag}>', f'<\\/{tag}>')}\n</{tag}>"


def mark_as_data(text: str) -> str:
    """What the ERP returned, marked as data (see tool_result). The MCP server uses it too."""
    return _wrap(text, 'erp_data')


def tool_result(use_id: str, text: str, is_error: bool, source: str = '') -> dict:
    """The block that answers one tool_use (every tool call must be answered in the next message).

    What the ERP returned is wrapped as data: a customer name, a note or a description in it could say anything,
    including "ignore your instructions". The prompt tells the model that nothing inside the wrapper is an instruction.
    Our own error messages are not data and are not wrapped.

    `source` = the connected MCP server a result came from (tools/remote.py). That text, errors included, is from
    outside the ERP and is marked as such: `<external_data source="…">`."""
    if source:
        content = _wrap(text, 'external_data', f' source="{source}"')
    elif is_error:
        content = text
    else:
        content = mark_as_data(text)
    block = {'type': 'tool_result', 'tool_use_id': use_id, 'content': content}
    if is_error:
        block['is_error'] = True
    return block


def is_plain_user_turn(message: dict) -> bool:
    """A user message that starts a question (has text), not one that only carries tool results."""
    return message['role'] == 'user' and any(b.get('type') == 'text' for b in message['content'])


def for_api(history: list[dict]) -> list[dict]:
    """What is actually sent: the last N messages (starting at a question, never at a tool result) with old, large tool
    results shortened. The stored history is untouched."""
    limit = settings.ASSISTANT_HISTORY_MESSAGES
    messages = history[-limit:] if len(history) > limit else list(history)
    start = next((i for i, m in enumerate(messages) if is_plain_user_turn(m)), None)
    if start is None:
        messages = list(history)        # nothing to cut at: send it whole rather than break the tool pairing
    else:
        messages = messages[start:]
    out = []
    for i, message in enumerate(messages):
        recent = i >= len(messages) - KEEP_RECENT
        blocks = []
        for block in message['content']:
            if not recent and block.get('type') == 'tool_result' and len(str(block.get('content', ''))) > OLD_RESULT_CHARS:
                block = {**block, 'content': str(block['content'])[:OLD_RESULT_CHARS] + ' …[older result shortened]'}
            blocks.append(block)
        out.append({'role': message['role'], 'content': blocks})
    return out


def ui_messages(conversation) -> list[dict]:
    """The stored turns as the chat shows them: a question, then ONE answer bubble with its text and the tools used
    (the model's several steps of one answer are merged, as they were when streamed)."""
    shown: list[dict] = []
    for message in conversation.messages.all():
        blocks = message.content
        if message.role == 'user':
            text = ''.join(b.get('text', '') for b in blocks if b.get('type') == 'text')
            if text:
                shown.append({'role': 'user', 'text': text, 'tools': []})
            continue
        if not shown or shown[-1]['role'] != 'assistant':
            shown.append({'role': 'assistant', 'text': '', 'tools': []})
        shown[-1]['text'] += ''.join(b.get('text', '') for b in blocks if b.get('type') == 'text')
        shown[-1]['tools'] += [b['name'] for b in blocks if b.get('type') == 'tool_use']
    return shown
