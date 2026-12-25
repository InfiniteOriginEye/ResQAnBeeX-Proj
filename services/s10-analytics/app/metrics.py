"""Prometheus metrics registry for S10 Analytics Service (`s10_*` prefix)."""

from prometheus_client import Counter, Gauge, Histogram

EVENTS_CONSUMED_TOTAL = Counter(
    "s10_events_consumed_total",
    "Total pipeline events consumed by bus and event_type",
    ["bus", "event_type"],
)

RAW_EVENTS_WRITTEN_TOTAL = Counter(
    "s10_raw_events_written_total",
    "Total unique raw_events rows persisted (excludes duplicates)",
)

ROLLUP_REFRESH_RUNS_TOTAL = Counter(
    "s10_rollup_refresh_runs_total",
    "Total rollup refresh runs by result (ok|fail)",
    ["result"],
)

ROLLUP_REFRESH_LATENCY_SECONDS = Histogram(
    "s10_rollup_refresh_latency_seconds",
    "Duration of rollup rebuild execution in seconds",
    buckets=(0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0),
)

ROLLUP_LAST_REFRESH_TIMESTAMP = Gauge(
    "s10_rollup_last_refresh_timestamp",
    "Unix timestamp of the last successful rollup refresh",
)

CONSUMER_RUNNING_GAUGE = Gauge(
    "s10_consumer_running",
    "Whether each bus consumer loop is running (1 or 0)",
    ["bus"],
)
