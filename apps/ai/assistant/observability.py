"""
What happened in a turn, without what was said.

Every question or approval decision writes one `TurnTrace` row (who, how long, model calls, tokens, which tools and how
long each took, how it ended): the usage report, the rate limit and troubleshooting use it. It never holds message text,
because conversations may hold payroll answers. A turn also logs one structured line.

OpenTelemetry is optional: when the `opentelemetry` SDK/exporter is configured by the deployment (OTEL_* environment), the
turn, each model call and each tool call become spans (attributes only, never content). Without it the calls are no-ops.
"""
import logging
import time

from .models import TurnTrace

log = logging.getLogger('erp.assistant')

try:                                                   # optional: spans only exist if the deployment sets up OpenTelemetry
    from opentelemetry import trace as _otel
    _tracer = _otel.get_tracer('erp.assistant')
except Exception:  # noqa: BLE001
    _otel = _tracer = None


def _ns(t: float) -> int:
    """A monotonic time as the wall-clock nanoseconds a span wants."""
    return int((time.time() - (time.monotonic() - t)) * 1e9)


class Trace:
    def __init__(self, user, conversation, kind: str, model: str = ''):
        self.user, self.conversation, self.kind, self.model = user, conversation, kind, model
        self.started = time.monotonic()
        self.status, self.error = TurnTrace.INCOMPLETE, ''
        self.model_calls, self.tokens, self.tools = 0, {'input': 0, 'output': 0, 'cached': 0}, []
        self._span = _tracer.start_span('assistant.turn', attributes={'assistant.kind': kind, 'assistant.model': model}) \
            if _tracer else None

    def _child(self, name: str, started: float, attributes: dict):
        if not _tracer:
            return
        parent = _otel.set_span_in_context(self._span)
        span = _tracer.start_span(name, context=parent, start_time=_ns(started), attributes=attributes)
        span.end(end_time=_ns(time.monotonic()))

    def model_call(self, started: float, usage: dict | None) -> None:
        self.model_calls += 1
        usage = usage or {}
        self.tokens['input'] += int(usage.get('input_tokens') or 0)
        self.tokens['output'] += int(usage.get('output_tokens') or 0)
        self.tokens['cached'] += int(usage.get('cached_tokens') or 0)
        self._child('assistant.model', started, {'tokens.input': int(usage.get('input_tokens') or 0),
                                                 'tokens.output': int(usage.get('output_tokens') or 0)})

    def tool(self, name: str, started: float, is_error: bool) -> None:
        self.tools.append({'name': name, 'ms': int((time.monotonic() - started) * 1000), 'error': bool(is_error)})
        self._child('assistant.tool', started, {'tool.name': name, 'tool.error': bool(is_error)})

    def finish(self) -> None:
        """Saves the row and the log line. Never raises: observing must not break a turn."""
        latency = int((time.monotonic() - self.started) * 1000)
        try:
            TurnTrace.objects.create(
                user=self.user, conversation=self.conversation, kind=self.kind, status=self.status, model=self.model[:80],
                latency_ms=latency, model_calls=self.model_calls, input_tokens=self.tokens['input'],
                output_tokens=self.tokens['output'], cached_tokens=self.tokens['cached'], tools=self.tools,
                error=self.error[:200])
        except Exception:  # noqa: BLE001
            log.exception('Could not save the assistant trace')
        log.info('assistant.turn kind=%s status=%s ms=%s model_calls=%s tokens_in=%s tokens_out=%s tools=%s',
                 self.kind, self.status, latency, self.model_calls, self.tokens['input'], self.tokens['output'],
                 ','.join(t['name'] for t in self.tools) or '-')
        if self._span is not None:
            self._span.set_attribute('assistant.status', self.status)
            self._span.end()
