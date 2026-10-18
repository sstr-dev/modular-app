"""Optional durable worker snapshots; Valkey remains authoritative for liveness."""

import asyncio
import logging
import queue
import threading
from contextlib import suppress
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, JsonValue
from sqlalchemy import JSON, DateTime, Uuid, select
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.session import Database
from app.core.workers.schemas import WorkerStatus

logger = logging.getLogger(__name__)


class WorkerRecord(Base):
    """Latest observed metadata per worker lifetime, independent of lease expiry."""

    __tablename__ = "worker_records"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    snapshot: Mapped[dict[str, JsonValue]] = mapped_column(JSON)


class WorkerHistoryPage(BaseModel):
    """Historical observations, never a claim of current worker availability."""

    enabled: bool
    snapshots: list[WorkerStatus]
    limit: int
    offset: int


async def read_history(database: Database, limit: int, offset: int) -> WorkerHistoryPage:
    """Read a bounded page of last-known worker snapshots."""
    async with database.transaction() as session:
        records = await session.scalars(
            select(WorkerRecord)
            .order_by(WorkerRecord.last_seen.desc(), WorkerRecord.id)
            .limit(limit)
            .offset(offset)
        )
        snapshots = [WorkerStatus.model_validate(record.snapshot) for record in records]
    return WorkerHistoryPage(enabled=True, snapshots=snapshots, limit=limit, offset=offset)


class WorkerArchive:
    """Coalesce snapshots off the heartbeat thread so database outages cannot stop leases."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.pending: queue.Queue[WorkerStatus] = queue.Queue(maxsize=1)
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, name="worker-archive", daemon=True)
        self.thread.start()

    def submit(self, status: WorkerStatus) -> None:
        """Keep the newest snapshot when storage is slower than the heartbeat."""
        with suppress(queue.Empty):
            self.pending.get_nowait()
        self.pending.put_nowait(status)

    async def _save(self, status: WorkerStatus) -> None:
        database = Database(self.database_url)
        try:
            async with asyncio.timeout(2):
                async with database.transaction() as session:
                    record = await session.get(WorkerRecord, status.id)
                    if record is None:
                        session.add(
                            WorkerRecord(
                                id=status.id,
                                last_seen=status.last_seen,
                                snapshot=status.model_dump(mode="json"),
                            )
                        )
                    else:
                        record.last_seen = status.last_seen
                        record.snapshot = status.model_dump(mode="json")
        finally:
            await database.close()

    def _run(self) -> None:
        while not self.stopping.is_set() or not self.pending.empty():
            try:
                status = self.pending.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                asyncio.run(self._save(status))
            except Exception:
                # Best-effort history must not affect execution or heartbeat publication.
                logger.warning("worker_metadata_persistence_unavailable")

    def close(self) -> None:
        """Allow a bounded final flush; database snapshots are best effort."""
        self.stopping.set()
        self.thread.join(timeout=3)
