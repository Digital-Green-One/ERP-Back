import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404, StreamingHttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import viewsets, status

from apps.core.system.services import feature_enabled
from common.permissions import ANY_EMPLOYEE
from common.tenancy import current_organization_id, use_organization

from . import llm as llm_module
from .agent import Assistant
from .gateway import InProcessGateway
from .models import Conversation
from .serializers import ChatSerializer, ResumeSerializer

# every staff member may use the assistant by default (an admin can narrow it under Access); it can only ever do
# what the signed-in user may do, because every tool is a call of the ERP API with their token
ACCESS = {'read': [ANY_EMPLOYEE], 'write': [ANY_EMPLOYEE]}


def ui_messages(conversation: Conversation) -> list[dict]:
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


def _own(request, pk) -> Conversation:
    """The caller's own conversation: nobody else's, whatever the id (conversations may hold payroll answers)."""
    try:
        return Conversation.objects.get(pk=pk, user=request.user)
    except (Conversation.DoesNotExist, ValidationError, ValueError) as exc:   # a malformed id is also "not yours"
        raise Http404 from exc


class StatusView(APIView):
    """Is the assistant set up (an API key on the server), and may it propose changes in this company."""
    permission_entity = 'assistant.chat'
    role_access = ACCESS

    def get(self, request):
        return Response({'configured': llm_module.configured(), 'model': settings.ASSISTANT_MODEL,
                         'changes_allowed': feature_enabled('assistant.allow_changes')})


class ConversationViewSet(viewsets.ViewSet):
    """The caller's own conversations: list, open one (messages and the change waiting for approval), delete."""
    permission_entity = 'assistant.chat'
    role_access = ACCESS

    def list(self, request):
        rows = Conversation.objects.filter(user=request.user)[:50]
        return Response([{'id': c.id, 'title': c.title, 'updated_at': c.updated_at} for c in rows])

    def retrieve(self, request, pk=None):
        conversation = _own(request, pk)
        pending = [{'id': a.tool_use_id, 'name': a.name, 'args': a.args}
                   for a in Assistant._pending(conversation) if a.is_write and a.status == 'pending']
        return Response({'id': conversation.id, 'title': conversation.title,
                         'messages': ui_messages(conversation), 'pending': pending})

    def destroy(self, request, pk=None):
        _own(request, pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def _sse(request, run):
    """Streams the events of `run(assistant)` as server-sent events.

    The generator runs AFTER the middleware has finished the request, when the company scope is already gone, so the
    scope is opened again inside it (otherwise every save would be unscoped or refused). The user, company and token
    are taken here, while they are still known.
    """
    user, org_id = request.user, current_organization_id()
    token = request.META.get('HTTP_AUTHORIZATION', '').split(' ', 1)[-1]
    gateway = InProcessGateway(token, request.get_host(), request.is_secure())

    def events():
        with use_organization(org_id):
            try:
                assistant = Assistant(user, gateway, llm_module.get_llm())
            except llm_module.LLMError as exc:
                yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
                return
            for event in run(assistant):
                yield f"data: {json.dumps(event, default=str, ensure_ascii=False)}\n\n"

    response = StreamingHttpResponse(events(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'      # nginx: do not hold the stream back
    return response


class ChatView(APIView):
    """A question: streams tool | token | approval | done | error events."""
    permission_entity = 'assistant.chat'
    permission_actions = {'POST': 'create'}
    role_access = ACCESS

    def post(self, request):
        data = ChatSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if data.validated_data.get('conversation_id'):
            conversation = _own(request, data.validated_data['conversation_id'])
        else:
            conversation = Conversation.objects.create(user=request.user)
        message = data.validated_data['message']
        return _sse(request, lambda assistant: assistant.ask(conversation, message))


class ResumeView(APIView):
    """The user's decision on the change(s) the assistant proposed; streams the rest of the answer."""
    permission_entity = 'assistant.chat'
    permission_actions = {'POST': 'create'}
    role_access = ACCESS

    def post(self, request):
        data = ResumeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        conversation = _own(request, data.validated_data['conversation_id'])
        approved = data.validated_data['approved']
        return _sse(request, lambda assistant: assistant.decide(conversation, approved))
