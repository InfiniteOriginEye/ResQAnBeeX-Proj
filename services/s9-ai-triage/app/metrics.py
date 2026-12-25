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

ML_PREDICTIONS_TOTAL = Counter(
    "s9_ml_predictions_total",
    "Total ML triage predictions emitted above confidence threshold",
    ["triage_level"],
)

ML_CONFIDENCE_HISTOGRAM = Histogram(
    "s9_ml_confidence_histogram",
    "Distribution of ML top-class prediction confidence scores",
    buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
)

ML_RULES_AGREEMENT_TOTAL = Counter(
    "s9_ml_rules_agreement_total",
    "Comparison outcome between ML prediction and deterministic rules baseline",
    ["result"],
)

ML_FALLBACK_TOTAL = Counter(
    "s9_ml_fallback_total",
    "Total times ML triage fell back to deterministic rules only",
    ["reason"],
)

ML_INFERENCE_LATENCY_SECONDS = Histogram(
    "s9_ml_inference_latency_seconds",
    "ML classifier inference wall-clock latency in seconds",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0),
)

DLQ_REPLAYS_TOTAL = Counter(
    "s9_dlq_replays_total",
    "Total single DLQ replay attempts by result (ok|failed|not_found|conflict)",
    ["result"],
)

DLQ_DELETES_TOTAL = Counter(
    "s9_dlq_deletes_total",
    "Total DLQ entries deleted via admin API",
)

DLQ_BULK_REPLAYS_TOTAL = Counter(
    "s9_dlq_bulk_replays_total",
    "Total bulk DLQ replay operations by result (ok|partial|failed)",
    ["result"],
)

DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL = Counter(
    "s9_dlq_replay_entries_reprocessed_total",
    "Total individual DLQ entries successfully requeued via single or bulk replay",
)

# Phase 23: ML versioning & drift metrics
ML_CURRENT_VERSION_INFO = Gauge(
    "s9_ml_current_version_info",
    "Active ML model version indicator (1 for loaded version)",
    ["version"],
)

ML_PREDICTION_DISTRIBUTION = Gauge(
    "s9_ml_prediction_distribution",
    "Current triage prediction distribution fraction (0-1) over drift window",
    ["triage_level"],
)

ML_BASELINE_DISTRIBUTION = Gauge(
    "s9_ml_baseline_distribution",
    "Training baseline triage distribution fraction (0-1) from model_meta.json",
    ["triage_level"],
)

ML_CONFIDENCE_MEAN_24H = Gauge(
    "s9_ml_confidence_mean_24h",
    "Mean ML confidence over recent drift window (ml/hybrid rows only)",
)

ML_CONFIDENCE_MEAN_BASELINE = Gauge(
    "s9_ml_confidence_mean_baseline",
    "Baseline mean ML confidence from model_meta.json (or default 0.75)",
)

ML_DRIFT_DETECTED = Gauge(
    "s9_ml_drift_detected",
    "Whether ML prediction drift is currently detected (0 or 1)",
)
