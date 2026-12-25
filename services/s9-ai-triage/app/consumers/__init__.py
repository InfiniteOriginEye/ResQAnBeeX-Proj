"""Consumer package for S9 incident intake (`incidents.created` / `incident.created`)."""

from app.consumers.base import (
    Consumer,
    IncidentHandler,
    decode_incident_message,
    handle_raw_message,
)
from app.consumers.composite import CompositeConsumer
from app.consumers.kafka import KafkaIncidentConsumer
from app.consumers.nats import NATSIncidentConsumer
from app.consumers.null import NullConsumer

__all__ = [
    "CompositeConsumer",
    "Consumer",
    "IncidentHandler",
    "KafkaIncidentConsumer",
    "NATSIncidentConsumer",
    "NullConsumer",
    "decode_incident_message",
    "handle_raw_message",
]
