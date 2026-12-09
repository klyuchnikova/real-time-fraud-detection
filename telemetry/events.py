import json
import logging
import os

from contextlib import nullcontext
from prometheus_client import Counter, Histogram

service = os.getenv("SERVICE_NAME", "beacon-api")
tracer = None
if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
    from opentelemetry import propagate, trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    tracer = trace.get_tracer("beacon")
latency = Histogram(
    "beacon_turn_seconds",
    "Queue to result",
    ["kind"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64, 128),
)
ttft = Histogram(
    "beacon_first_token_seconds",
    "First token",
    ["kind"],
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 16),
)
tokens = Counter("beacon_input_tokens", "Prompt tokens", ["kind", "source"])
errors = Counter("beacon_errors", "Task failures", ["kind"])
transitions = Counter("beacon_transitions", "Turn outcomes", ["status"])


def span(name, incoming=None):
    if tracer is None:
        return nullcontext()
    ctx = propagate.extract({"traceparent": incoming}) if incoming else None
    return tracer.start_as_current_span(name, context=ctx)


def parent():
    if tracer is None:
        return None
    carrier = {}
    propagate.inject(carrier)
    return carrier.get("traceparent")


def event(name, **fields):
    trace_id = trace.get_current_span().get_span_context().trace_id if tracer else 0
    for key in ("user_id", "run_id", "turn_id"):
        if tracer and fields.get(key):
            trace.get_current_span().set_attribute(key, str(fields[key]))
    logging.getLogger(service).warning(
        json.dumps(
            dict(event=name, trace_id=format(trace_id, "032x"), **fields), default=str
        )
    )


if os.getenv("EVENT_DIR"):
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        f"{os.environ['EVENT_DIR']}/{service}.jsonl", maxBytes=2000000, backupCount=2
    )
    logging.getLogger(service).addHandler(handler)
    logging.getLogger("uvicorn.error").addHandler(handler)
