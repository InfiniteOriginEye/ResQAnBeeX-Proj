"""Consumer package for S6 triage intake (`triage.completed`)."""

from app.consumers.base import (
    Consumer,
    TriageHandler,
    decode_triage_message,
    handle_raw_triage_message,
)
from app.consumers.composite import CompositeConsumer
from app.consumers.kafka import KafkaTriageConsumer
from app.consumers.nats import NATSTriageConsumer
from app.consumers.null import NullConsumer

__all__ = [
    "CompositeConsumer",
    "Consumer",
    "KafkaTriageConsumer",
    "NATSTriageConsumer",
    "NullConsumer",
    "TriageHandler",
    "decode_triage_message",
    "handle_raw_triage_message",
]
