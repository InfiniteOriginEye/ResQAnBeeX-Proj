"""Consumer package for S3 dispatch intake (`dispatch.ready`)."""

from app.consumers.base import (
    Consumer,
    DispatchHandler,
    MalformedDispatchError,
    ReservationRaceError,
    decode_dispatch_message,
    handle_raw_dispatch_message,
)
from app.consumers.composite import CompositeConsumer
from app.consumers.kafka import KafkaDispatchConsumer
from app.consumers.nats import NATSDispatchConsumer
from app.consumers.null import NullConsumer

__all__ = [
    "CompositeConsumer",
    "Consumer",
    "DispatchHandler",
    "KafkaDispatchConsumer",
    "MalformedDispatchError",
    "NATSDispatchConsumer",
    "NullConsumer",
    "ReservationRaceError",
    "decode_dispatch_message",
    "handle_raw_dispatch_message",
]
