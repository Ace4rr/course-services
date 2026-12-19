from celery import Celery

from src.core.config import get_settings

settings = get_settings()
broker_url = settings.celery.broker_url
result_backend = settings.celery.result_backend

celery_app = Celery(
    "course_service",
    broker=broker_url,
    backend=result_backend,
    include=["src.tasks.course_tasks"],
)

celery_app.conf.update(
    broker_url=broker_url,
    result_backend=result_backend,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_always_eager=settings.celery.task_always_eager,
    task_eager_propagates=True,
    beat_schedule={
        "process-outbox-every-10s": {
            "task": "course_service.process_outbox_events",
            "schedule": 10.0,
        },
        "cleanup-stale-submissions-every-15m": {
            "task": "course_service.cleanup_stale_submissions",
            "schedule": 900.0,
        },
    },
)
