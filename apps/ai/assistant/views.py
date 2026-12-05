import json
from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import viewsets, status
from rest_framework.decorators import action

from apps.core.system.services import feature_enabled
from common.permissions import ANY_EMPLOYEE
from common.tenancy import current_organization_id, use_organization

from . import llm as llm_module
from . import knowledge, mcp, sandbox
from .agent import Assistant
from .history import ui_messages
from .gateway import InProcessGateway
from .mcp_client import McpClient, McpError
from .models import Conversation, KnowledgeDocument, McpConnector, TurnTrace
from .observability import Trace
from .session import Session
from .store import ConversationStore
from .serializers import (ChatSerializer, ConnectorSerializer, ConnectorToolsSerializer, DocumentSerializer,
                          ResumeSerializer)
from .tools import remote

# every staff member may use the assistant by default (an admin can narrow it under Access); it can only ever do
# what the signed-in user may do, because every tool is a call of the ERP API with their token
ACCESS = {'read': [ANY_EMPLOYEE], 'write': [ANY_EMPLOYEE]}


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
        return Response({'configured': llm_module.configured(), **llm_module.describe(),
                         'changes_allowed': feature_enabled('assistant.allow_changes'), 'sandbox': sandbox.name()})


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
                   for a in ConversationStore(conversation).pending() if a.is_write and a.status == 'pending']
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


class UsageView(APIView):
    """What the assistant cost and how it went in this company (metadata only, never message text): admins and managers."""
    permission_entity = 'assistant.usage'
    role_access = {'read': ['manager']}

    def get(self, request):
        try:
            days = min(max(int(request.query_params.get('days', 30)), 1), 365)
        except ValueError:
            days = 30
        rows = TurnTrace.objects.filter(created_at__gte=timezone.now() - timedelta(days=days))
        sums = dict(turns=Count('id'), input_tokens=Sum('input_tokens'), output_tokens=Sum('output_tokens'),
                    cached_tokens=Sum('cached_tokens'), errors=Count('id', filter=Q(status=TurnTrace.ERROR)),
                    avg_ms=Avg('latency_ms'))
        tools = Counter()
        failed = Counter()
        for used in rows.values_list('tools', flat=True)[:5000]:
            for t in used or []:
                tools[t['name']] += 1
                failed[t['name']] += bool(t.get('error'))
        return Response({
            'days': days,
            'totals': rows.aggregate(**sums),
            'by_user': list(rows.values('user_id', 'user__email').annotate(**sums).order_by('-turns')[:20]),
            'by_day': list(rows.annotate(day=TruncDate('created_at')).values('day').annotate(**sums).order_by('day')),
            'tools': [{'name': n, 'calls': c, 'errors': failed[n]} for n, c in tools.most_common(15)],
        })


class McpView(APIView):
    """The tools as an MCP server (JSON-RPC over POST), read-only, with the caller's own token. Off until the company
    switches the feature on. Needs the same access as the chat."""
    permission_entity = 'assistant.chat'
    permission_actions = {'POST': 'create'}
    role_access = ACCESS
    http_method_names = ['post', 'options']

    def post(self, request):
        if not feature_enabled('assistant.mcp'):
            return Response({'error': 'MCP access is switched off for this company.'}, status=status.HTTP_403_FORBIDDEN)
        body = request.data
        session = Session.build(request.user)
        token = request.META.get('HTTP_AUTHORIZATION', '').split(' ', 1)[-1]
        gateway = InProcessGateway(token, request.get_host(), request.is_secure())

        def respond(message):
            # a tool call is a turn for the usage report; list / ping / initialize are not
            is_call = isinstance(message, dict) and message.get('method') == 'tools/call'
            trace = Trace(request.user, None, TurnTrace.MCP, 'mcp') if is_call else None
            result = mcp.handle(message, session, gateway, on_tool=trace.tool if trace else None)
            if trace:
                trace.status = TurnTrace.ERROR if any(t['error'] for t in trace.tools) else TurnTrace.OK
                trace.finish()
            return result

        if isinstance(body, list):                    # a batch
            replies = [r for r in (respond(m) for m in body) if r is not None]
            return Response(replies) if replies else Response(status=status.HTTP_202_ACCEPTED)
        reply = respond(body)
        return Response(reply) if reply is not None else Response(status=status.HTTP_202_ACCEPTED)


class KnowledgeViewSet(viewsets.ViewSet):
    """The company's documents the assistant may search: administrators and managers add, list and remove them."""
    permission_entity = 'assistant.knowledge'
    role_access = {'read': ['manager'], 'write': ['manager']}

    @staticmethod
    def _row(document):
        return {'id': document.id, 'title': document.title, 'characters': len(document.text),
                'chunks': document.chunks.count(), 'updated_at': document.updated_at}

    def list(self, request):
        return Response([self._row(d) for d in KnowledgeDocument.objects.order_by('title')])

    def create(self, request):
        data = DocumentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not feature_enabled('assistant.knowledge'):
            return Response({'error': 'Company documents are switched off: turn on the feature first.'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            document = knowledge.add_document(data.validated_data['title'], data.validated_data['text'], request.user)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self._row(document), status=status.HTTP_201_CREATED)

    def destroy(self, request, pk=None):
        try:
            KnowledgeDocument.objects.get(pk=pk).delete()
        except (KnowledgeDocument.DoesNotExist, ValidationError, ValueError) as exc:
            raise Http404 from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class ConnectorViewSet(viewsets.ViewSet):
    """Other MCP servers whose tools the assistant may use in this company. Administrators and managers only.

    A connector holds an address and the NAME of a token variable (never a token). Refresh asks the server which tools it
    has; each tool then starts switched off, and the administrator sets it to `ask` (every call waits for the user's
    approval) or `read` (runs at once). Nothing here is ever sent to a model except the tools switched on."""
    permission_entity = 'assistant.connectors'
    permission_actions = {'refresh': 'edit', 'set_tools': 'edit'}
    role_access = {'read': ['manager'], 'write': ['manager']}

    @staticmethod
    def _row(connector):
        tools = connector.tools if isinstance(connector.tools, list) else []
        return {
            'id': connector.id, 'name': connector.name, 'url': connector.url, 'token_env': connector.token_env,
            'token_set': bool(remote.token_for(connector.token_env)) if connector.token_env else None,
            'is_active': connector.is_active, 'checked_at': connector.checked_at, 'last_error': connector.last_error,
            'tools': [{'name': t.get('name'), 'description': t.get('description', ''), 'mode': t.get('mode', 'off'),
                       'read_only_hint': bool(t.get('read_only_hint'))} for t in tools],
        }

    @staticmethod
    def _get(pk) -> McpConnector:
        try:
            return McpConnector.objects.get(pk=pk)
        except (McpConnector.DoesNotExist, ValidationError, ValueError) as exc:
            raise Http404 from exc

    @staticmethod
    def _bad(message):
        return Response({'error': message}, status=status.HTTP_400_BAD_REQUEST)

    @staticmethod
    def _enabled_elsewhere(exclude=None) -> int:
        rows = McpConnector.objects.filter(is_active=True)
        if exclude is not None:
            rows = rows.exclude(pk=exclude)
        return sum(1 for c in rows for t in (c.tools or []) if t.get('mode') in ('ask', 'read'))

    def list(self, request):
        return Response([self._row(c) for c in McpConnector.objects.all()])

    def create(self, request):
        data = ConnectorSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if not feature_enabled(remote.FEATURE):
            return self._bad('External tools are switched off: turn on the feature first.')
        if McpConnector.objects.count() >= settings.ASSISTANT_MCP_MAX_CONNECTORS:
            return self._bad(f"At most {settings.ASSISTANT_MCP_MAX_CONNECTORS} connections per company.")
        name, url, token_env = v.get('name', '').strip(), v.get('url', '').strip(), v.get('token_env', '').strip()
        try:
            remote.validate(name, url, token_env)
        except McpError as exc:
            return self._bad(str(exc))
        if McpConnector.objects.filter(name=name).exists():
            return self._bad(f"A connection named '{name}' already exists.")
        connector = McpConnector.objects.create(name=name, url=url, token_env=token_env, created_by=request.user)
        return Response(self._row(connector), status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        connector = self._get(pk)
        data = ConnectorSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        url, token_env = v.get('url', connector.url).strip(), v.get('token_env', connector.token_env).strip()
        try:
            remote.validate(connector.name, url, token_env)                  # the name never changes: tools carry it
        except McpError as exc:
            return self._bad(str(exc))
        if url != connector.url:
            connector.tools, connector.checked_at, connector.last_error = [], None, ''   # another server: choose its tools again
        connector.url, connector.token_env = url, token_env
        connector.is_active = v.get('is_active', connector.is_active)
        connector.save()
        return Response(self._row(connector))

    def destroy(self, request, pk=None):
        self._get(pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='refresh')
    def refresh(self, request, pk=None):
        """Connects, reads the server's tools and keeps the mode already chosen for tools that are still there."""
        connector = self._get(pk)
        if not feature_enabled(remote.FEATURE):
            return self._bad('External tools are switched off: turn on the feature first.')
        try:
            found = McpClient(connector.url, remote.token_for(connector.token_env)).list_tools()
        except McpError as exc:
            connector.last_error = str(exc)[:200]
            connector.save(update_fields=['last_error', 'updated_at'])
            return self._bad(str(exc))
        modes = {t.get('name'): t.get('mode', 'off') for t in connector.tools or []}
        connector.tools = [{**t, 'mode': modes.get(t['name'], 'off')} for t in found]
        connector.checked_at, connector.last_error = timezone.now(), ''
        connector.save()
        return Response(self._row(connector))

    @action(detail=True, methods=['put'], url_path='tools')
    def set_tools(self, request, pk=None):
        """Sets the mode of tools: {"modes": {"search_docs": "read", "send_email": "ask", "delete_all": "off"}}."""
        connector = self._get(pk)
        data = ConnectorToolsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        modes = data.validated_data['modes']
        known = {t.get('name') for t in connector.tools or []}
        unknown = sorted(set(modes) - known)
        if unknown:
            return self._bad(f"This connection has no tool named {', '.join(unknown)}. Refresh it first.")
        tools = [{**t, 'mode': modes.get(t['name'], t.get('mode', 'off'))} for t in connector.tools]
        enabled = sum(1 for t in tools if t['mode'] in ('ask', 'read')) + (self._enabled_elsewhere(connector.pk) if connector.is_active else 0)
        if enabled > settings.ASSISTANT_MCP_MAX_TOOLS:
            return self._bad(f"At most {settings.ASSISTANT_MCP_MAX_TOOLS} external tools can be switched on in a company: "
                             'every one is sent to the model with each question.')
        connector.tools = tools
        connector.save(update_fields=['tools', 'updated_at'])
        return Response(self._row(connector))
