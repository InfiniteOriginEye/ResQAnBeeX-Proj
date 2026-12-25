"""Bus-agnostic consumer protocol and Kafka/NATS/Null/Composite consumers for `triage.completed`."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

import structlog
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.metrics import CONSUME_DUPLICATE_TOTAL, CONSUME_MALFORMED_TOTAL, CONSUMER_RUNNING_GAUGE
from app.models import ConsumerDlq
from app.schemas import TriageIn

logger = structlog.get_logger(__name__)

TriageHandler = Callable[[TriageIn, str], Awaitable[Any]]


class Consumer(Protocol):
    name: str
    is_running: bool

    def status(self) -> str: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def run(self, on_triage: TriageHandler) -> None: ...


def decode_triage_message(raw_bytes: bytes) -> tuple[TriageIn | None, str | None]:
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid_json: {exc}"
    if not isinstance(raw, dict):
        return None, "payload_must_be_object"
    try:
        return TriageIn.model_validate(raw), None
    except ValidationError as exc:
        return None, f"triage_schema_invalid: {exc.errors()}"


async def record_consumer_dlq(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    bus: str,
    topic: str,
    raw_text: str,
    error: str,
) -> None:
    now = datetime.now(UTC)
    async with session_factory() as session:
        session.add(
            ConsumerDlq(
                id=uuid.uuid4(),
                source_bus=bus,
                source_topic=topic,
                raw_message=raw_text,
                last_error=error,
                attempts=1,
                created_at=now,
                failed_at=now,
            )
        )
        await session.commit()


async def handle_raw_triage_message(
    raw_bytes: bytes,
    *,
    bus: str,
    topic: str,
    on_triage: TriageHandler,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> bool:
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    triage, err = decode_triage_message(raw_bytes)
    if err is not None or triage is None:
        CONSUME_MALFORMED_TOTAL.labels(bus=bus).inc()
        logger.warning("s2.consume.malformed", bus=bus, error=err)
        if session_factory is not None:
            await record_consumer_dlq(
                session_factory,
                bus=bus,
                topic=topic,
                raw_text=raw_text,
                error=err or "invalid",
            )
        return True
    await on_triage(triage, bus)
    return True


class NullConsumer:
    name: str = "null"

    def __init__(self) -> None:
        self.is_running = False

    def status(self) -> str:
        return "disabled"

    async def start(self) -> None:
        self.is_running = False

    async def stop(self) -> None:
        self.is_running = False

    async def run(self, on_triage: TriageHandler) -> None:
        return None


class KafkaTriageConsumer:
    name: str = "kafka"

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str = "triage.completed",
        group_id: str = "s2-review-dashboard",
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self.group_id = group_id
        self.session_factory = session_factory
        self._consumer: Any = None
        self.is_running = False
        self._stop_event = asyncio.Event()

    def status(self) -> str:
        return "running" if self.is_running else "stopped"

    async def start(self) -> None:
        from aiokafka import AIOKafkaConsumer

        self._consumer = AIOKafkaConsumer(
            self.topic,
            bootstrap_servers=self.bootstrap_servers,
            group_id=self.group_id,
            auto_offset_reset="earliest",
            enable_auto_commit=False,
        )
        await self._consumer.start()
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

    async def run(self, on_triage: TriageHandler) -> None:
        if self._consumer is None:
            return
        try:
            while not self._stop_event.is_set():
                try:
                    batch = await self._consumer.getmany(timeout_ms=1000, max_records=25)
                except Exception as exc:
                    logger.error("s2.consume.poll_error", bus=self.name, error=str(exc))
                    await asyncio.sleep(1.0)
                    continue
                for _tp, records in batch.items():
                    for rec in records:
                        try:
                            ok = await handle_raw_triage_message(
                                rec.value,
                                bus=self.name,
                                topic=self.topic,
                                on_triage=on_triage,
                                session_factory=self.session_factory,
                            )
                            if ok:
                                await self._consumer.commit()
                        except Exception as exc:
                            logger.error("s2.consume.error", bus=self.name, error=str(exc))
                            await asyncio.sleep(1.0)
                            break
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)


class NATSTriageConsumer:
    name: str = "nats"

    def __init__(
        self,
        url: str,
        subject: str = "triage.completed",
        durable: str = "s2-review-dashboard",
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.url = url
        self.subject = subject
        self.durable = durable
        self.session_factory = session_factory
        self._nc: Any = None
        self._js: Any = None
        self._sub: Any = None
        self.is_running = False
        self._stop_event = asyncio.Event()

    def status(self) -> str:
        return "running" if self.is_running else "stopped"

    async def start(self) -> None:
        import nats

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

    async def run(self, on_triage: TriageHandler) -> None:
        if self._js is None:
            return
        try:
            self._sub = await self._js.pull_subscribe(self.subject, durable=self.durable)
            while not self._stop_event.is_set():
                try:
                    msgs = await self._sub.fetch(batch=10, timeout=1.0)
                except Exception as exc:
                    if "timeout" in str(exc).lower():
                        continue
                    logger.error("s2.consume.poll_error", bus=self.name, error=str(exc))
                    await asyncio.sleep(1.0)
                    continue
                for msg in msgs:
                    try:
                        ok = await handle_raw_triage_message(
                            msg.data,
                            bus=self.name,
                            topic=self.subject,
                            on_triage=on_triage,
                            session_factory=self.session_factory,
                        )
                        if ok:
                            await msg.ack()
                        else:
                            await msg.nak()
                    except Exception as exc:
                        logger.error("s2.consume.error", bus=self.name, error=str(exc))
                        await msg.nak()
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)


class CompositeConsumer:
    def __init__(self, consumers: Sequence[Consumer], lru_size: int = 1000) -> None:
        self.consumers: list[Consumer] = list(consumers)
        self._lru_size = lru_size
        self._seen: OrderedDict[str, None] = OrderedDict()

    def statuses(self) -> dict[str, str]:
        by_name = {c.name: c for c in self.consumers}
        return {
            bus: (by_name[bus].status() if bus in by_name else "disabled")
            for bus in ("kafka", "nats")
        }

    async def start(self) -> None:
        for c in self.consumers:
            try:
                await c.start()
            except Exception as exc:
                logger.error("s2.consumer.start_failed", bus=c.name, error=str(exc))

    async def stop(self) -> None:
        for c in self.consumers:
            await c.stop()

    async def run(self, on_triage: TriageHandler) -> None:
        async def _deduped(triage: TriageIn, bus: str) -> Any:
            key = str(triage.id)
            if key in self._seen:
                self._seen.move_to_end(key)
                CONSUME_DUPLICATE_TOTAL.labels(bus=bus).inc()
                return None
            res = await on_triage(triage, bus)
            self._seen[key] = None
            self._seen.move_to_end(key)
            while len(self._seen) > self._lru_size:
                self._seen.popitem(last=False)
            return res

        if not self.consumers:
            return
        await asyncio.gather(*(c.run(_deduped) for c in self.consumers))
