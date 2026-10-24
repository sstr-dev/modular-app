from unittest.mock import Mock

import pytest
from redis.exceptions import RedisError
from sqlmodel import select

from app.core.exceptions import DomainError
from app.modules.apps.models import ApplicationJob, ApplicationRecord
from app.modules.apps.tasks import TASK_NAME
from app.modules.audit.models import AuditLog
from app.modules.workers import service, store
from app.workers.celery_app import celery_app

pytestmark = pytest.mark.anyio


@pytest.fixture
def tracking(monkeypatch):
    # Redis tracking and the Celery broker are external boundaries; SQL stays real.
    mocks = {name: Mock() for name in ("read_task", "task_change", "request_cancel")}
    mocks["request_cancel"].return_value = True
    for name, mock in mocks.items():
        monkeypatch.setattr(store, name, mock)
    mocks["revoke"] = Mock()
    monkeypatch.setattr(celery_app.control, "revoke", mocks["revoke"])
    return mocks


def task_record(state="queued", name="generic.task"):
    return {
        "id": "a" * 32,
        "name": name,
        "state": state,
        "created_at": 1,
        "updated_at": 1,
        "worker_name": "worker-a",
    }


async def test_queued_task_revoke_never_terminates_worker(db, tracking):
    tracking["read_task"].return_value = task_record()
    await service.revoke_task(db, "worker-a", "a" * 32)
    tracking["revoke"].assert_called_once_with("a" * 32, terminate=False)
    tracking["request_cancel"].assert_called_once_with("a" * 32)


@pytest.mark.parametrize(
    "record,worker,status",
    [
        (None, None, 404),
        (task_record("succeeded"), None, 409),
        (task_record("active"), None, 409),
        (task_record(), "other-worker", 409),
    ],
)
async def test_unsafe_cancellation_has_no_side_effects(
    db, tracking, record, worker, status
):
    tracking["read_task"].return_value = record
    with pytest.raises(DomainError) as error:
        await service.revoke_task(db, worker, "a" * 32)
    assert error.value.status_code == status
    tracking["revoke"].assert_not_called()
    tracking["request_cancel"].assert_not_called()
    tracking["task_change"].assert_not_called()


async def test_tracking_failure_is_service_unavailable(db, tracking):
    tracking["read_task"].side_effect = RedisError("unavailable")
    with pytest.raises(DomainError) as error:
        await service.revoke_task(db, None, "a" * 32)
    assert error.value.status_code == 503
    tracking["revoke"].assert_not_called()


@pytest.mark.parametrize("status", ["queued", "running"])
async def test_application_cancellation_preserves_running_lock(db, tracking, status):
    app = ApplicationRecord(id="sample", name="Sample", install_method="upload")
    db.add(app)
    await db.flush()
    job = ApplicationJob(
        id="a" * 32,
        task_id="a" * 32,
        application_id=app.id,
        active_application_id=app.id,
        application_revision=1,
        operation="install",
        status=status,
        created_at=1,
    )
    db.add(job)
    await db.commit()
    tracking["read_task"].return_value = task_record(
        "active" if status == "running" else "queued", TASK_NAME
    )
    await service.revoke_task(db, None, job.task_id, actor="admin@example.com")
    await db.refresh(job)
    if status == "queued":
        assert job.status == "failed"
        assert job.active_application_id is None
        assert job.finished_at is not None
        tracking["task_change"].assert_called_once_with(
            job.task_id, TASK_NAME, "cancelled"
        )
        tracking["request_cancel"].assert_not_called()
        action = "apps.install.cancelled"
    else:
        assert job.status == "running"
        assert job.active_application_id == "sample"
        assert job.finished_at is None
        tracking["request_cancel"].assert_called_once_with(job.task_id)
        tracking["task_change"].assert_not_called()
        action = "apps.cancel.requested"
    tracking["revoke"].assert_not_called()
    audit = (await db.exec(select(AuditLog).where(AuditLog.action == action))).one()
    assert audit.username == "admin@example.com"
