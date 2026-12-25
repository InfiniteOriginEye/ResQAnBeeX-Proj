"""Prometheus metrics registry for S9 AI/ML Triage (`s9_*` prefix)."""

from prometheus_client import Counter, Gauge, Histogram

INCIDENTS_CONSUMED_TOTAL = Counter(
    "s9_incidents_consumed_total",
    "Total incidents consumed from event bus",
    ["bus", "source"],
)

INCIDENTS_DUPLICATE_TOTAL = Counter(
    "s9_incidents_duplicate_total",
    "Total duplicate incident deliveries skipped idempotently",
    ["bus"],
)

INCIDENTS_MALFORMED_TOTAL = Counter(
    "s9_incidents_malformed_total",
    "Total malformed messages routed to incidents.dlq",
    ["bus"],
)

TRIAGE_COMPLETED_TOTAL = Counter(
    "s9_triage_completed_total",
    "Total incidents successfully triaged and persisted",
    ["triage_level"],
)

TRIAGE_METHOD_TOTAL = Counter(
    "s9_triage_method_total",
    "Total triage decisions by method (rules|ml|hybrid)",
    ["method"],
)

TRIAGE_LATENCY_SECONDS = Histogram(
    "s9_triage_latency_seconds",
    "End-to-end triage processing latency (engine + DB commit)",
    buckets=(0.05, 0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0),
)

EVENT_PUBLISH_ATTEMPTS_TOTAL = Counter(
    "s9_event_publish_attempts_total",
    "Total outbox event publish attempts by bus and result",
    ["bus", "result"],
)

EVENT_PUBLISH_FAILURES_TOTAL = Counter(
    "s9_event_publish_failures_total",
    "Total outbox event publish failures by bus",
    ["bus"],
)

OUTBOX_PENDING_GAUGE = Gauge(
    "s9_outbox_pending",
    "Current number of unpublished rows in triage_outbox",
)

DLQ_DEPTH_GAUGE = Gauge(
    "s9_dlq_depth",
    "Current number of rows in triage_dlq",
)

CONSUMER_RUNNING_GAUGE = Gauge(
    "s9_consumer_running",
    "Whether the consumer loop for each bus is currently running (1 or 0)",
    ["bus"],
)
