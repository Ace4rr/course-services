import logging
from typing import Any

import redis
from celery import Task

from src.core.config import get_settings
from src.infrastructure.celery_app import celery_app

logger = logging.getLogger(__name__)
_eager_done_keys: set[str] = set()


def _get_sync_redis() -> redis.Redis | None:
    settings = get_settings()
    if settings.celery.task_always_eager:
        return None
    return redis.Redis.from_url(settings.redis.url, decode_responses=True)


def _acquire_idempotency_lock(key: str, ttl: int) -> bool:
    client = _get_sync_redis()
    if client is None:
        if key in _eager_done_keys:
            return False
        _eager_done_keys.add(key)
        return True
    try:
        return bool(client.set(key, "IN_PROGRESS", nx=True, ex=ttl))
    finally:
        client.close()


def _mark_idempotency_done(key: str, ttl: int) -> None:
    client = _get_sync_redis()
    if client is None:
        _eager_done_keys.add(key)
        return
    try:
        client.set(key, "DONE", ex=ttl)
    finally:
        client.close()


def _release_idempotency_lock(key: str) -> None:
    client = _get_sync_redis()
    if client is None:
        _eager_done_keys.discard(key)
        return
    try:
        client.delete(key)
    finally:
        client.close()


@celery_app.task(
    bind=True,
    name="course_service.dispatch_submission_check",
    max_retries=3,
    time_limit=30,
    soft_time_limit=26,
)
def dispatch_submission_check(
    self: Task,
    submission_id: str,
    idempotency_key: str,
    simulate_failure: bool = False,
) -> dict[str, Any]:
    settings = get_settings()
    lock_key = f"task:dispatch_submission:{idempotency_key}"
    if not _acquire_idempotency_lock(lock_key, ttl=settings.redis.idempotency_ttl):
        logger.info("Duplicate task skipped: key=%s", lock_key)
        return {"status": "skipped", "submission_id": submission_id}
    try:
        if simulate_failure:
            raise ConnectionError("External checker service unavailable")
        logger.info("Dispatched submission_id=%s for checking", submission_id)
        _mark_idempotency_done(lock_key, ttl=settings.redis.idempotency_ttl)
        return {"status": "dispatched", "submission_id": submission_id}
    except ConnectionError as exc:
        _release_idempotency_lock(lock_key)
        countdown = 2**self.request.retries
        logger.warning(
            "Retry %s/%s for submission_id=%s in %ss",
            self.request.retries + 1,
            self.request.max_retries,
            submission_id,
            countdown,
        )
        raise self.retry(exc=exc, countdown=countdown)


@celery_app.task(
    bind=True,
    name="course_service.send_course_notification",
    autoretry_for=(ConnectionError, TimeoutError),
    retry_kwargs={"max_retries": 3},
    retry_backoff=True,
    retry_jitter=True,
    time_limit=15,
)
def send_course_notification(
    self: Task,
    course_id: str,
    event_type: str,
    idempotency_key: str,
) -> dict[str, str]:
    settings = get_settings()
    lock_key = f"task:notify:{idempotency_key}"

    if not _acquire_idempotency_lock(lock_key, ttl=settings.redis.idempotency_ttl):
        logger.info("Duplicate notification skipped: key=%s", lock_key)
        return {"status": "skipped", "course_id": course_id}

    try:
        logger.info("Notification sent: course_id=%s event=%s", course_id, event_type)
        _mark_idempotency_done(lock_key, ttl=settings.redis.idempotency_ttl)
        return {"status": "sent", "course_id": course_id, "event": event_type}
    except (ConnectionError, TimeoutError):
        _release_idempotency_lock(lock_key)
        raise


@celery_app.task(name="course_service.process_outbox_events", time_limit=30)
def process_outbox_events() -> dict[str, int]:
    processed_count = 0
    logger.debug("Outbox sweep completed: processed=%d", processed_count)
    return {"processed": processed_count}


@celery_app.task(name="course_service.cleanup_stale_submissions", time_limit=60)
def cleanup_stale_submissions() -> dict[str, int]:
    updated_count = 0
    logger.debug("Stale submissions cleanup completed: updated=%d", updated_count)
    return {"updated": updated_count}
