"""Prometheus metrics registry for S4/S5 Drone Stack (`s45_*` prefix)."""

from prometheus_client import Counter, Gauge

TELEMETRY_RECEIVED_TOTAL = Counter(
    "s45_telemetry_received_total",
    "Total telemetry POSTs received per drone",
    ["drone_id"],
)

TELEMETRY_EVENTS_PUBLISHED_TOTAL = Counter(
    "s45_telemetry_events_published_total",
    "Total drone.telemetry events published to the bus",
)

DRONES_REGISTERED_TOTAL = Counter(
    "s45_drones_registered_total",
    "Total drone registrations (including auto-registrations)",
)

DISPATCH_ORDERS_CREATED_TOTAL = Counter(
    "s45_dispatch_orders_created_total",
    "Total dispatch orders created",
)

DISPATCHES_FAILED_TOTAL = Counter(
    "s45_dispatches_failed_total",
    "Total failed dispatch attempts by reason",
    ["reason"],
)

DRONES_ARRIVED_TOTAL = Counter(
    "s45_drones_arrived_total",
    "Total unique drone arrivals per mission",
    ["mission_id"],
)

MISSIONS_AUTO_COMPLETED_TOTAL = Counter(
    "s45_missions_auto_completed_total",
    "Total missions auto-completed via S3",
)

MISSION_PROGRESS_EVENTS_PUBLISHED_TOTAL = Counter(
    "s45_mission_progress_events_published_total",
    "Total mission.progress events published to the bus",
)

EVENTS_CONSUMED_TOTAL = Counter(
    "s45_events_consumed_total",
    "Total bus events consumed by bus and event_type",
    ["bus", "event_type"],
)

CONSUMER_RUNNING_GAUGE = Gauge(
    "s45_consumer_running",
    "Whether each bus consumer loop is running (1 or 0)",
    ["bus"],
)

ACTIVE_MISSIONS_GAUGE = Gauge(
    "s45_active_missions",
    "Number of dispatch orders currently dispatched or in_flight",
)
