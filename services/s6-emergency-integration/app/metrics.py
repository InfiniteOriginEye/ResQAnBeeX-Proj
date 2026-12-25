"""Prometheus metrics registry for S6 Emergency Data Integration (`s6_*` prefix)."""

from prometheus_client import Counter, Gauge, Histogram

TRIAGE_CONSUMED_TOTAL = Counter(
    "s6_triage_consumed_total",
    "Total triage.completed events consumed",
    ["bus"],
)

TRIAGE_DUPLICATE_TOTAL = Counter(
    "s6_triage_duplicate_total",
    "Total duplicate triage_result_id deliveries skipped idempotently",
    ["bus"],
)

TRIAGE_MALFORMED_TOTAL = Counter(
    "s6_triage_malformed_total",
    "Total malformed or unprocessable triage messages routed to DLQ",
    ["bus"],
)

S1_FETCH_ATTEMPTS_TOTAL = Counter(
    "s6_s1_fetch_attempts_total",
    "Total HTTP fetch attempts to S1",
    ["result"],
)

S1_FETCH_LATENCY_SECONDS = Histogram(
    "s6_s1_fetch_latency_seconds",
    "Latency of HTTP GET /api/v1/incidents/{id} calls to S1",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

DISPATCH_DECIDED_TOTAL = Counter(
    "s6_dispatch_decided_total",
    "Total dispatch decisions persisted",
    ["decision"],
)

DISPATCH_REASONS_TOTAL = Counter(
    "s6_dispatch_reasons_total",
    "Total blocked dispatch reasons grouped by prefix before first colon",
    ["reason_prefix"],
)

EVALUATE_LATENCY_SECONDS = Histogram(
    "s6_evaluate_latency_seconds",
    "Latency of deterministic dispatch feasibility evaluation",
    buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0),
)

EVENT_PUBLISH_ATTEMPTS_TOTAL = Counter(
    "s6_event_publish_attempts_total",
    "Total outbox event publish attempts by bus and result",
    ["bus", "result"],
)

EVENT_PUBLISH_FAILURES_TOTAL = Counter(
    "s6_event_publish_failures_total",
    "Total outbox event publish failures by bus",
    ["bus"],
)

OUTBOX_PENDING_GAUGE = Gauge(
    "s6_outbox_pending",
    "Current number of unpublished rows in integration_outbox",
)

DLQ_DEPTH_GAUGE = Gauge(
    "s6_dlq_depth",
    "Current number of rows in integration_dlq",
)

CONSUMER_RUNNING_GAUGE = Gauge(
    "s6_consumer_running",
    "Whether the consumer loop for each bus is currently running (1 or 0)",
    ["bus"],
)

FLEET_STATE_RECEIVED_TOTAL = Counter(
    "s6_fleet_state_received_total",
    "Total fleet.state events received from bus",
    ["bus"],
)

FLEET_STATE_DUPLICATE_TOTAL = Counter(
    "s6_fleet_state_duplicate_total",
    "Total duplicate fleet.state events skipped idempotently",
    ["bus"],
)

FLEET_STATE_APPLIED_TOTAL = Counter(
    "s6_fleet_state_applied_total",
    "Total fleet.state events applied to resource_inventory",
    ["base_id"],
)

FLEET_STATE_STALE_TOTAL = Counter(
    "s6_fleet_state_stale_total",
    "Total stale fleet.state events skipped due to older assigned_at",
    ["base_id"],
)

FLEET_STATE_MALFORMED_TOTAL = Counter(
    "s6_fleet_state_malformed_total",
    "Total malformed fleet.state messages routed to DLQ",
    ["bus"],
)

RESERVED_UNITS_GAUGE = Gauge(
    "s6_reserved_units_gauge",
    "Current reserved unit count synced from S3 fleet.state",
    ["base_id", "unit_type", "unit_subtype"],
)

FLEET_SYNC_RUNS_TOTAL = Counter(
    "s6_fleet_sync_runs_total",
    "Total bootstrap/reconcile sync cycles by result (ok|fail) and phase (bootstrap|reconcile)",
    ["result", "phase"],
)

FLEET_SYNC_BASES_APPLIED_TOTAL = Counter(
    "s6_fleet_sync_bases_applied_total",
    "Total per-base bootstrap/reconcile snapshot outcomes (ok|skipped)",
    ["result"],
)

FLEET_SYNC_LAST_SUCCESS_TIMESTAMP = Gauge(
    "s6_fleet_sync_last_success_timestamp",
    "Unix timestamp of last successful bootstrap or reconciliation cycle",
)

FLEET_SYNC_LAST_ERROR_TIMESTAMP = Gauge(
    "s6_fleet_sync_last_error_timestamp",
    "Unix timestamp of last failed bootstrap or reconciliation attempt",
)

DLQ_REPLAYS_TOTAL = Counter(
    "s6_dlq_replays_total",
    "Total single DLQ replay attempts by result (ok|failed|not_found|conflict)",
    ["result"],
)

DLQ_DELETES_TOTAL = Counter(
    "s6_dlq_deletes_total",
    "Total DLQ entries deleted via admin API",
)

DLQ_BULK_REPLAYS_TOTAL = Counter(
    "s6_dlq_bulk_replays_total",
    "Total bulk DLQ replay operations by result (ok|partial|failed)",
    ["result"],
)

DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL = Counter(
    "s6_dlq_replay_entries_reprocessed_total",
    "Total individual DLQ entries successfully requeued via single or bulk replay",
)

CONFIG_DRIFT_CHECKS_TOTAL = Counter(
    "s6_config_drift_checks_total",
    "Total config drift checks executed by result (ok|drift|fetch_error)",
    ["result"],
)

CONFIG_DRIFT_DETECTED_GAUGE = Gauge(
    "s6_config_drift_detected",
    "Whether static capacity drift currently exists between S3 and S6 (0 or 1)",
)

CONFIG_DRIFT_ITEMS_GAUGE = Gauge(
    "s6_config_drift_items_gauge",
    "Total number of currently drifted base/type/subtype entries",
)

CONFIG_DRIFT_ITEMS_BY_TYPE_GAUGE = Gauge(
    "s6_config_drift_items_by_type",
    "Count of drifted items grouped by drift_type",
    ["drift_type"],
)
