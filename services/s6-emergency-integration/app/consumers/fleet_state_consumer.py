"""Dedicated fleet.state consumers (Kafka, NATS, Composite) separate from triage.completed."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import nats
import structlog
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from nats.aio.client import Client as NATSClient
from nats.js import JetStreamContext
from pydantic import ValidationError

from app.metrics import (
    CONSUMER_RUNNING_GAUGE,
    FLEET_STATE_MALFORMED_TOTAL,
    FLEET_STATE_RECEIVED_TOTAL,
)
from app.schemas import FleetStateIn

logger = structlog.get_logger(__name__)

FleetStateHandler = Callable[[FleetStateIn, str], Awaitable[Any]]
DlqPublisher = Callable[[dict[str, Any]], Awaitable[None]]


def decode_fleet_state_message(raw_bytes: bytes) -> tuple[FleetStateIn | None, str | None]:
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid_json: {exc}"
    if not isinstance(raw, dict):
        return None, "payload_must_be_object"
    try:
        return FleetStateIn.model_validate(raw), None
    except ValidationError as exc:
        return None, f"fleet_state_schema_invalid: {exc.errors()}"


async def handle_raw_fleet_state_message(
    raw_bytes: bytes,
    bus: str,
    on_fleet_state: FleetStateHandler,
    dlq_publish: DlqPublisher | None = None,
) -> bool:
    FLEET_STATE_RECEIVED_TOTAL.labels(bus=bus).inc()
    event, err = decode_fleet_state_message(raw_bytes)
    if err is not None or event is None:
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        FLEET_STATE_MALFORMED_TOTAL.labels(bus=bus).inc()
        logger.warning("s6.fleet_state.malformed", bus=bus, error=err)
        if dlq_publish is not None:
            try:
                await dlq_publish(
                    {
                        "bus": bus,
                        "raw": raw_text,
                        "reason": "fleet_state_schema_invalid",
                        "error": err,
                    }
                )
            except Exception as dlq_exc:
                logger.error("s6.fleet_state.dlq_publish_failed", bus=bus, error=str(dlq_exc))
        return True

    await on_fleet_state(event, bus)
    return True


class KafkaFleetStateConsumer:
    name: str = "fleet_state_kafka"

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str = "fleet.state",
        group_id: str = "s6-fleet-sync",
        dlq_topic: str = "fleet.state.dlq",
        consumer_client: Any | None = None,
        dlq_producer: Any | None = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self.group_id = group_id
        self.dlq_topic = dlq_topic
        self._consumer = consumer_client
        self._dlq_producer = dlq_producer
        self.is_running = False
        self._stop_event = asyncio.Event()

    def status(self) -> str:
        return "running" if self.is_running else "stopped"

    async def start(self) -> None:
        if self._consumer is None:
            self._consumer = AIOKafkaConsumer(
                self.topic,
                bootstrap_servers=self.bootstrap_servers,
                group_id=self.group_id,
                auto_offset_reset="earliest",
                enable_auto_commit=False,
            )
            await self._consumer.start()
        if self._dlq_producer is None:
            self._dlq_producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                acks="all",
                value_serializer=lambda v: json.dumps(v, separators=(",", ":"), default=str).encode(
                    "utf-8"
                ),
            )
            await self._dlq_producer.start()
        self._stop_event.clear()
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)

    async def stop(self) -> None:
        self._stop_event.set()
        self.is_running = False
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
        if self._consumer is not None:
            try:
                await self._consumer.stop()
            finally:
                self._consumer = None
        if self._dlq_producer is not None:
            try:
                await self._dlq_producer.stop()
            finally:
                self._dlq_producer = None

    async def _publish_dlq(self, payload: dict[str, Any]) -> None:
        if self._dlq_producer is not None:
            await self._dlq_producer.send_and_wait(self.dlq_topic, value=payload)

    async def process_record(self, record: Any, on_fleet_state: FleetStateHandler) -> bool:
        try:
            should_commit = await handle_raw_fleet_state_message(
                raw_bytes=record.value,
                bus="kafka",
                on_fleet_state=on_fleet_state,
                dlq_publish=self._publish_dlq,
            )
        except Exception as exc:
            logger.error("s6.fleet_state.consume_error", bus="kafka", error=str(exc))
            return False

        if should_commit and self._consumer is not None:
            await self._consumer.commit()
            return True
        return False

    async def run(self, on_fleet_state: FleetStateHandler) -> None:
        if self._consumer is None:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
            return
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)
        try:
            while not self._stop_event.is_set():
                try:
                    batch = await self._consumer.getmany(timeout_ms=1000, max_records=25)
                except Exception as exc:
                    logger.error("s6.fleet_state.poll_error", bus="kafka", error=str(exc))
                    await asyncio.sleep(1.0)
                    continue
                for _tp, records in batch.items():
                    for record in records:
                        ok = await self.process_record(record, on_fleet_state)
                        if not ok:
                            await asyncio.sleep(1.0)
                            break
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)


class NATSFleetStateConsumer:
    name: str = "fleet_state_nats"

    def __init__(
        self,
        url: str,
        subject: str = "fleet.state",
        durable: str = "s6-fleet-sync",
        dlq_subject: str = "fleet.state.dlq",
    ) -> None:
        self.url = url
        self.subject = subject
        self.durable = durable
        self.dlq_subject = dlq_subject
        self._nc: NATSClient | None = None
        self._js: JetStreamContext | None = None
        self._sub: Any = None
        self.is_running = False
        self._stop_event = asyncio.Event()

    def status(self) -> str:
        return "running" if self.is_running else "stopped"

    async def start(self) -> None:
        self._nc = await nats.connect(servers=[self.url])
        self._js = self._nc.jetstream()
        self._stop_event.clear()
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)

    async def stop(self) -> None:
        self._stop_event.set()
        self.is_running = False
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
        if self._sub is not None:
            try:
                await self._sub.unsubscribe()
            except Exception:
                pass
            self._sub = None
        if self._nc is not None:
            try:
                await self._nc.drain()
            finally:
                await self._nc.close()
            self._nc = None
            self._js = None

    async def _publish_dlq(self, payload: dict[str, Any]) -> None:
        if self._nc is not None and self._nc.is_connected:
            raw = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
            if self._js is not None:
                await self._js.publish(self.dlq_subject, raw)
            else:
                await self._nc.publish(self.dlq_subject, raw)

    async def run(self, on_fleet_state: FleetStateHandler) -> None:
        if self._js is None:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
            return
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)
        try:
            self._sub = await self._js.pull_subscribe(self.subject, durable=self.durable)
            while not self._stop_event.is_set():
                try:
                    msgs = await self._sub.fetch(batch=10, timeout=1.0)
                except TimeoutError:
                    continue
                except Exception as exc:
                    if "timeout" in str(exc).lower():
                        continue
                    logger.error("s6.fleet_state.poll_error", bus="nats", error=str(exc))
                    await asyncio.sleep(1.0)
                    continue
                for msg in msgs:
                    try:
                        ok = await handle_raw_fleet_state_message(
                            raw_bytes=msg.data,
                            bus="nats",
                            on_fleet_state=on_fleet_state,
                            dlq_publish=self._publish_dlq,
                        )
                        if ok:
                            await msg.ack()
                        else:
                            await msg.nak()
                    except Exception as exc:
                        logger.error("s6.fleet_state.consume_error", bus="nats", error=str(exc))
                        await msg.nak()
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)


class NullFleetStateConsumer:
    name: str = "fleet_state_null"

    def __init__(self) -> None:
        self.is_running = False

    def status(self) -> str:
        return "disabled"

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def run(self, on_fleet_state: FleetStateHandler) -> None:
        return None


class CompositeFleetStateConsumer:
    def __init__(self, consumers: Sequence[Any]) -> None:
        self.consumers: list[Any] = list(consumers)

    def statuses(self) -> dict[str, str]:
        by_name = {c.name: c for c in self.consumers}
        return {
            key: (by_name[key].status() if key in by_name else "disabled")
            for key in ("fleet_state_kafka", "fleet_state_nats")
        }

    async def start(self) -> None:
        for c in self.consumers:
            try:
                await c.start()
            except Exception as exc:
                logger.error("s6.fleet_state.start_failed", bus=c.name, error=str(exc))

    async def stop(self) -> None:
        for c in self.consumers:
            await c.stop()

    async def run(self, on_fleet_state: FleetStateHandler) -> None:
        if not self.consumers:
            return
        await asyncio.gather(*(c.run(on_fleet_state) for c in self.consumers))
