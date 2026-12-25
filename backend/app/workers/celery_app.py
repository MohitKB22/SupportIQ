from celery import Celery

from app.core.config import settings

celery = Celery("supportiq", broker=settings.REDIS_URL, include=["app.workers.tasks"])
celery.conf.update(
    task_ignore_result=True, task_acks_late=True, worker_prefetch_multiplier=1, task_time_limit=120, timezone="UTC",
    task_always_eager=settings.TASKS_EAGER, broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 600, "socket_connect_timeout": 2, "max_retries": 1},
    beat_schedule={"sla": {"task": "app.workers.tasks.check_sla", "schedule": 60.0},
                   "unassigned": {"task": "app.workers.tasks.check_unassigned", "schedule": 60.0},
                   "cleanup": {"task": "app.workers.tasks.clean_up", "schedule": 86400.0}})
celery.autodiscover_tasks(["app.workers"])
import app.workers.tasks  # noqa: E402,F401
