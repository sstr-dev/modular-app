"""Worker entry point: celery -A app.workers.celery_app:celery_app worker.

API and worker must share DATABASE_URL and the same WEBAPPS_ROOT storage.
Jobs are tracked in SQL; no Celery result backend is required.
"""

from celery import Celery

from app.modules.apps.tasks import register_tasks
from app.workers.config import get_settings
from app.workers.tracking import register_tracking

celery_app = Celery(
    "modular_app", broker=get_settings().CELERY_BROKER_URL.get_secret_value()
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_publish_retry=False,
    broker_connection_timeout=5,
    worker_prefetch_multiplier=1,
    broker_transport_options={"socket_connect_timeout": 5, "socket_timeout": 5},
)
register_tasks(celery_app)
register_tracking(celery_app)
