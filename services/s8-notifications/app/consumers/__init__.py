"""Multi-topic event consumers for S8 Notification Service."""

from app.consumers.base import EventHandler, decode_mission_event, handle_raw_mission_event
from app.consumers.composite import CompositeConsumer
from app.consumers.kafka import KafkaMissionConsumer
from app.consumers.nats import NATSMissionConsumer
from app.consumers.null import NullConsumer

__all__ = [
    "CompositeConsumer",
    "EventHandler",
    "KafkaMissionConsumer",
    "NATSMissionConsumer",
    "NullConsumer",
    "decode_mission_event",
    "handle_raw_mission_event",
]
