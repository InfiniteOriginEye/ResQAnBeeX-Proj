"""Prometheus metrics registry for S3 Swarm Command (`s3_*` prefix)."""

from prometheus_client import Counter, Gauge, Histogram

DISPATCH_CONSUMED_TOTAL = Counter(
    "s3_dispatch_consumed_total",
    "Total dispatch.ready events consumed",
    ["bus"],
)

DISPATCH_DUPLICATE_TOTAL = Counter(
    "s3_dispatch_duplicate_total",
    "Total duplicate dispatch_decision_id deliveries skipped idempotently",
    ["bus"],
)

DISPATCH_MALFORMED_TOTAL = Counter(
    "s3_dispatch_malformed_total",
    "Total malformed or unprocessable dispatch.ready messages routed to DLQ",
    ["bus"],
)

S1_FETCH_ATTEMPTS_TOTAL = Counter(
    "s3_s1_fetch_attempts_total",
    "Total HTTP fetch attempts to S1",
    ["result"],
)

S1_FETCH_LATENCY_SECONDS = Histogram(
    "s3_s1_fetch_latency_seconds",
    "Latency of HTTP GET /api/v1/incidents/{id} calls to S1",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

MISSION_CREATED_TOTAL = Counter(
    "s3_mission_created_total",
    "Total missions persisted by status (assigned|rejected)",
    ["status"],
)

MISSION_REJECTED_REASON_TOTAL = Counter(
    "s3_mission_rejected_reason_total",
    "Total rejected missions by outcome_reason",
    ["reason"],
)

RESERVATION_CREATED_TOTAL = Counter(
    "s3_reservation_created_total",
    "Total unit reservations created",
    ["unit_type", "unit_subtype"],
)

RESERVATION_RACE_RETRIES_TOTAL = Counter(
    "s3_reservation_race_retries_total",
    "Total retries triggered by concurrent reservation IntegrityError",
)

EVENT_PUBLISH_ATTEMPTS_TOTAL = Counter(
    "s3_event_publish_attempts_total",
    "Total outbox event publish attempts by bus and result",
    ["bus", "result"],
)

EVENT_PUBLISH_FAILURES_TOTAL = Counter(
    "s3_event_publish_failures_total",
    "Total outbox event publish failures by bus",
    ["bus"],
)

OUTBOX_PENDING_GAUGE = Gauge(
    "s3_outbox_pending",
    "Current number of unpublished rows in swarm_outbox",
)

DLQ_DEPTH_GAUGE = Gauge(
    "s3_dlq_depth",
    "Current number of rows in swarm_dlq",
)

ACTIVE_MISSIONS_GAUGE = Gauge(
    "s3_active_missions",
    "Total assigned missions (Phase 6 has no completion state)",
)

ACTIVE_RESERVATIONS_GAUGE = Gauge(
    "s3_active_reservations",
    "Active reserved units grouped by unit_type",
    ["unit_type"],
)

FLEET_CAPACITY_TOTAL_GAUGE = Gauge(
    "s3_fleet_capacity_total",
    "Configured fleet unit capacity loaded from bases.yaml",
    ["base_id", "unit_type", "unit_subtype"],
)

CONSUMER_RUNNING_GAUGE = Gauge(
    "s3_consumer_running",
    "Whether the consumer loop for each bus is currently running (1 or 0)",
    ["bus"],
)

FLEET_STATE_BUILT_TOTAL = Counter(
    "s3_fleet_state_built_total",
    "Total fleet.state snapshots built",
    ["base_id"],
)

FLEET_STATE_OUTBOX_ROWS_CREATED_TOTAL = Counter(
    "s3_fleet_state_outbox_rows_created_total",
    "Total fleet.state outbox rows persisted",
)

FLEET_STATE_PUBLISH_ATTEMPTS_TOTAL = Counter(
    "s3_fleet_state_publish_attempts_total",
    "Total fleet.state publish attempts by bus and result",
    ["bus", "result"],
)

FLEET_STATE_PUBLISH_FAILURES_TOTAL = Counter(
    "s3_fleet_state_publish_failures_total",
    "Total fleet.state publish failures by bus",
    ["bus"],
)

MISSION_COMPLETED_TOTAL = Counter(
    "s3_mission_completed_total",
    "Total missions transitioned to completed",
)

MISSION_ABORTED_TOTAL = Counter(
    "s3_mission_aborted_total",
    "Total missions transitioned to aborted",
)

MISSION_COMPLETED_REASON_TOTAL = Counter(
    "s3_mission_completed_reason_total",
    "Total completed missions by completion_reason",
    ["reason"],
)

MISSION_ABORTED_REASON_TOTAL = Counter(
    "s3_mission_aborted_reason_total",
    "Total aborted missions by abort_reason",
    ["reason"],
)

RESERVATION_RELEASED_TOTAL = Counter(
    "s3_reservation_released_total",
    "Total reserved units released on mission completion or abort",
    ["unit_type", "unit_subtype"],
)

MISSIONS_AUTO_ABORTED_TOTAL = Counter(
    "s3_missions_auto_aborted_total",
    "Total stuck missions auto-aborted by the timeout sweeper",
)

TIMEOUT_SWEEPER_RUNS_TOTAL = Counter(
    "s3_timeout_sweeper_runs_total",
    "Total timeout sweeper cycles executed by result (ok|error)",
    ["result"],
)

TIMEOUT_SWEEPER_LATENCY_SECONDS = Histogram(
    "s3_timeout_sweeper_latency_seconds",
    "Duration of a full timeout sweeper cycle in seconds",
    buckets=(0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0),
)

TIMEOUT_SWEEPER_LAST_RUN_TIMESTAMP = Gauge(
    "s3_timeout_sweeper_last_run_timestamp",
    "Unix timestamp of the last completed timeout sweeper cycle",
)

MISSIONS_IN_PROGRESS_TOTAL = Counter(
    "s3_missions_in_progress_total",
    "Total missions transitioned from assigned to in_progress",
)

MISSIONS_TOUCHED_TOTAL = Counter(
    "s3_missions_touched_total",
    "Total successful heartbeat /touch calls resetting mission timeout",
)

MISSIONS_EXTENDED_TOTAL = Counter(
    "s3_missions_extended_total",
    "Total successful POST /extend calls overriding mission timeout deadline",
)

TIMEOUT_OVERRIDE_MINUTES_TOTAL = Histogram(
    "s3_timeout_override_minutes_total",
    "Distribution of extra_minutes passed to POST /extend",
    buckets=(5, 15, 30, 60, 120, 240, 480, 1440),
)

TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL = Counter(
    "s3_timeout_sweeper_manual_runs_total",
    "Total manual sweep runs triggered via POST /api/v1/admin/sweep",
)

MISSION_STARTED_EVENTS_PUBLISHED_TOTAL = Counter(
    "s3_mission_started_events_published_total",
    "Total mission.started outbox events created on assigned -> in_progress transition",
)

MISSION_EVENTS_QUERIED_TOTAL = Counter(
    "s3_mission_events_queried_total",
    "Total GET /api/v1/missions/{id}/events requests served",
)

DLQ_REPLAYS_TOTAL = Counter(
    "s3_dlq_replays_total",
    "Total single DLQ replay attempts by result (ok|failed|not_found|conflict)",
    ["result"],
)

DLQ_DELETES_TOTAL = Counter(
    "s3_dlq_deletes_total",
    "Total DLQ entries deleted via admin API",
)

DLQ_BULK_REPLAYS_TOTAL = Counter(
    "s3_dlq_bulk_replays_total",
    "Total bulk DLQ replay operations by result (ok|partial|failed)",
    ["result"],
)

DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL = Counter(
    "s3_dlq_replay_entries_reprocessed_total",
    "Total individual DLQ entries successfully requeued via single or bulk replay",
)

RESERVATIONS_SPILLOVER_TOTAL = Counter(
    "s3_reservations_spillover_total",
    "Total units allocated from secondary spillover subtypes rather than primary subtype",
    ["unit_type", "primary_subtype"],
)

MISSIONS_WITH_SPILLOVER_TOTAL = Counter(
    "s3_missions_with_spillover_total",
    "Total missions where at least one unit was allocated via spillover",
)
