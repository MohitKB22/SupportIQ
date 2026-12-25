"""Hands work to Celery by name, so request code never imports the jobs."""
import logging

from app.core.config import settings

log = logging.getLogger("supportiq")


def enqueue(task: str, *args) -> None:
    from app.workers.celery_app import celery
    try:
        if settings.TASKS_EAGER:
            celery.tasks[f"app.workers.tasks.{task}"].apply(args=args)
        else:
            celery.send_task(f"app.workers.tasks.{task}", args=args)
    except Exception:
        # The change is already saved. A broker problem must not turn it into an error for the user.
        log.exception("could not queue job", extra={"task": task})
