"""Multi-topic consumers for S10 Analytics Service."""

from app.consumers.base import EventHandler, decode_pipeline_event, handle_raw_pipeline_event
from app.consumers.composite import CompositeConsumer
from app.consumers.kafka import KafkaAnalyticsConsumer
from app.consumers.nats import NATSAnalyticsConsumer
from app.consumers.null import NullConsumer

__all__ = [
    "CompositeConsumer",
    "EventHandler",
    "KafkaAnalyticsConsumer",
    "NATSAnalyticsConsumer",
    "NullConsumer",
    "decode_pipeline_event",
    "handle_raw_pipeline_event",
]
