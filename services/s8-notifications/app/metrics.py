"""Prometheus metrics registry for S8 Notification Service (`s8_*` prefix)."""

from prometheus_client import Counter, Gauge, Histogram

EVENTS_CONSUMED_TOTAL = Counter(
    "s8_events_consumed_total",
    "Total mission.* events consumed by bus and event_type",
    ["bus", "event_type"],
)

DELIVERIES_CREATED_TOTAL = Counter(
    "s8_deliveries_created_total",
    "Total new delivery rows inserted",
    ["event_type"],
)

DELIVERIES_SUCCEEDED_TOTAL = Counter(
    "s8_deliveries_succeeded_total",
    "Total webhook deliveries succeeded (2xx)",
    ["event_type"],
)

DELIVERIES_FAILED_TOTAL = Counter(
    "s8_deliveries_failed_total",
    "Total failed delivery attempts (scheduled for retry)",
    ["event_type"],
)

DELIVERIES_TO_DLQ_TOTAL = Counter(
    "s8_deliveries_to_dlq_total",
    "Total deliveries moved to notification_dlq after max attempts",
    ["event_type"],
)

DELIVERY_ATTEMPTS_TOTAL = Counter(
    "s8_delivery_attempts_total",
    "Total webhook delivery HTTP attempts including retries",
    ["event_type"],
)

DELIVERY_LATENCY_SECONDS = Histogram(
    "s8_delivery_latency_seconds",
    "Elapsed time from delivery.created_at to successful delivery",
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 300.0),
)

DELIVERY_HTTP_STATUS_TOTAL = Counter(
    "s8_delivery_http_status_total",
    "HTTP response status code counts from webhook delivery attempts",
    ["status_code"],
)

DELIVERIES_PENDING_GAUGE = Gauge(
    "s8_deliveries_pending",
    "Current count of pending/failed deliveries in notification_deliveries",
)

DLQ_DEPTH_GAUGE = Gauge(
    "s8_dlq_depth",
    "Current count of rows in notification_dlq",
)

ACTIVE_SUBSCRIPTIONS_GAUGE = Gauge(
    "s8_active_subscriptions",
    "Count of webhook subscriptions grouped by enabled flag",
    ["enabled"],
)

SWEEPER_RUNS_TOTAL = Counter(
    "s8_sweeper_runs_total",
    "Total delivery sweeper cycles by result",
    ["result"],
)

SWEEPER_LATENCY_SECONDS = Histogram(
    "s8_sweeper_latency_seconds",
    "Duration of a delivery sweeper cycle in seconds",
    buckets=(0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0, 30.0),
)

CONSUMER_RUNNING_GAUGE = Gauge(
    "s8_consumer_running",
    "Whether each bus consumer loop is running (1 or 0)",
    ["bus"],
)

DLQ_REPLAYS_TOTAL = Counter(
    "s8_dlq_replays_total",
    "Total single DLQ replay attempts by result",
    ["result"],
)

DLQ_DELETES_TOTAL = Counter(
    "s8_dlq_deletes_total",
    "Total DLQ entries deleted via admin API",
)

DLQ_BULK_REPLAYS_TOTAL = Counter(
    "s8_dlq_bulk_replays_total",
    "Total bulk DLQ replay operations by result",
    ["result"],
)

DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL = Counter(
    "s8_dlq_replay_entries_reprocessed_total",
    "Total DLQ entries requeued via single or bulk replay",
)
