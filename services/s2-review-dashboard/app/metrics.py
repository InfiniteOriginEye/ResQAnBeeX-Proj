"""Prometheus metrics for S2 Review Dashboard."""

from prometheus_client import Counter, Gauge

REVIEWS_CREATED_TOTAL = Counter(
    "s2_reviews_created_total",
    "Total triage events converted into S2 review requests",
    ["initial_status"],
)
REVIEWS_DECIDED_TOTAL = Counter(
    "s2_reviews_decided_total",
    "Total review decisions recorded",
    ["decision", "actor_role"],
)
REVIEW_SLA_BREACH_COUNT = Counter(
    "s2_review_sla_breach_count",
    "Total reviews auto-approved due to SLA timeout",
)
REVIEW_PENDING_COUNT = Gauge(
    "s2_review_pending_count",
    "Current count of pending review requests",
)
REVIEW_SLA_SWEEPER_LAST_RUN_TS = Gauge(
    "s2_review_sla_sweeper_last_run_timestamp",
    "Unix timestamp of the last successful SLA sweeper run",
)
OUTBOX_PENDING_GAUGE = Gauge(
    "s2_outbox_pending",
    "Number of unpublished rows in review_outbox",
)
OUTBOX_PUBLISH_FAILURES_TOTAL = Counter(
    "s2_event_publish_failures_total",
    "Total failed publish attempts from S2 outbox",
    ["bus"],
)
DLQ_DEPTH_GAUGE = Gauge(
    "s2_dlq_depth",
    "Current total entries in S2 review_dlq + consumer_dlq",
)
CONSUMER_RUNNING_GAUGE = Gauge(
    "s2_consumer_running",
    "1 when S2 consumer is running for a bus, else 0",
    ["bus"],
)
CONSUME_DUPLICATE_TOTAL = Counter(
    "s2_triage_duplicate_total",
    "Duplicate triage.completed events skipped",
    ["bus"],
)
CONSUME_MALFORMED_TOTAL = Counter(
    "s2_triage_malformed_total",
    "Malformed triage.completed events sent to consumer_dlq",
    ["bus"],
)
