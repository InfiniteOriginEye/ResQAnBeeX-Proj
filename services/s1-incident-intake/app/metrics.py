"""Prometheus metrics registry for S1 Incident Intake & Triage.

Note on failure counter naming (§4.3 / §4.6):
Standardized on `s1_event_publish_failures_total{bus}` (instead of
`s1_kafka_publish_failures_total`) so both NATS and Kafka failures share one metric.
"""

from prometheus_client import Counter, Gauge, Histogram

INCIDENTS_INGESTED_TOTAL = Counter(
    "s1_incidents_ingested_total",
    "Total incidents successfully ingested and committed",
    ["source", "severity"],
)

INCIDENTS_DUPLICATE_TOTAL = Counter(
    "s1_incidents_duplicate_total",
    "Total duplicate incident submissions rejected with 409",
    ["source"],
)

EVENT_PUBLISH_ATTEMPTS_TOTAL = Counter(
    "s1_event_publish_attempts_total",
    "Total outbox event publish attempts by bus and result",
    ["bus", "result"],
)

EVENT_PUBLISH_FAILURES_TOTAL = Counter(
    "s1_event_publish_failures_total",
    "Total outbox event publish failures by bus",
    ["bus"],
)

WEBHOOK_AUTH_FAILURES_TOTAL = Counter(
    "s1_webhook_auth_failures_total",
    "Total webhook authentication failures (invalid/missing HMAC)",
    ["path"],
)

OUTBOX_PENDING_GAUGE = Gauge(
    "s1_outbox_pending",
    "Current number of unpublished rows in incident_outbox",
)

DLQ_DEPTH_GAUGE = Gauge(
    "s1_dlq_depth",
    "Current number of rows in incident_dlq",
)

INGEST_LATENCY_SECONDS = Histogram(
    "s1_ingest_latency_seconds",
    "Latency of incident ingestion (DB transaction + enrichment)",
    buckets=(0.005, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0),
)

WEBSOCKET_CONNECTIONS_GAUGE = Gauge(
    "s1_websocket_connections",
    "Active WebSocket connections on /ws/incidents",
)

DLQ_REPLAYS_TOTAL = Counter(
    "s1_dlq_replays_total",
    "Total single DLQ replay attempts by result (ok|failed|not_found|conflict)",
    ["result"],
)

DLQ_DELETES_TOTAL = Counter(
    "s1_dlq_deletes_total",
    "Total DLQ entries deleted via admin API",
)

DLQ_BULK_REPLAYS_TOTAL = Counter(
    "s1_dlq_bulk_replays_total",
    "Total bulk DLQ replay operations by result (ok|partial|failed)",
    ["result"],
)

DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL = Counter(
    "s1_dlq_replay_entries_reprocessed_total",
    "Total individual DLQ entries successfully requeued via single or bulk replay",
)
