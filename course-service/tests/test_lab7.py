import asyncio

import pytest
from fastapi.testclient import TestClient

from src.core import services

from src.core.config import get_settings
from src.infrastructure.redis_client import redis_adapter
from src.tasks import course_tasks
from src.web.app import create_app
from src.web.routers import courses_router, service_router
from src.web.schemas import CourseCreate

pytestmark = pytest.mark.unit


def test_rate_limit_middleware_blocks_when_exceeded(monkeypatch) -> None:
    async def fake_check_rate_limit(
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        return False, 15

    monkeypatch.setattr(redis_adapter, "check_rate_limit", fake_check_rate_limit)
    settings = get_settings()
    app = create_app(settings=settings, routers=(service_router, courses_router))
    client = TestClient(app)

    response = client.get("/api/v1/courses")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "15"
    assert response.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"


def test_celery_tasks_idempotency_eager(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings.celery, "task_always_eager", True)
    course_tasks._eager_done_keys.clear()

    first_dispatch = course_tasks.dispatch_submission_check.apply(
        args=["sub-1", "idem-1"],
    ).get()
    second_dispatch = course_tasks.dispatch_submission_check.apply(
        args=["sub-1", "idem-1"],
    ).get()
    assert first_dispatch == {"status": "dispatched", "submission_id": "sub-1"}
    assert second_dispatch == {"status": "skipped", "submission_id": "sub-1"}

    first_notify = course_tasks.send_course_notification.apply(
        args=["c-1", "course.created", "idem-2"],
    ).get()
    second_notify = course_tasks.send_course_notification.apply(
        args=["c-1", "course.created", "idem-2"],
    ).get()
    assert first_notify == {
        "status": "sent",
        "course_id": "c-1",
        "event": "course.created",
    }
    assert second_notify == {"status": "skipped", "course_id": "c-1"}


def test_periodic_tasks_run() -> None:
    assert course_tasks.process_outbox_events() == {"processed": 0}
    assert course_tasks.cleanup_stale_submissions() == {"updated": 0}


def test_cache_enabled_vs_disabled(monkeypatch) -> None:
    store: dict[str, str] = {}
    get_calls = 0
    set_calls = 0

    async def fake_get(key: str) -> str | None:
        nonlocal get_calls
        get_calls += 1
        return store.get(key)

    async def fake_set(key: str, value: str, ttl: int) -> None:
        nonlocal set_calls
        set_calls += 1
        store[key] = value

    async def fake_delete(*keys: str) -> None:
        for key in keys:
            store.pop(key, None)

    async def fake_incr(key: str) -> int:
        value = int(store.get(key, "0")) + 1
        store[key] = str(value)
        return value

    monkeypatch.setattr(redis_adapter, "get", fake_get)
    monkeypatch.setattr(redis_adapter, "set", fake_set)
    monkeypatch.setattr(redis_adapter, "delete", fake_delete)
    monkeypatch.setattr(redis_adapter, "incr", fake_incr)

    async def run() -> None:
        settings = get_settings()
        services._courses.clear()
        payload = CourseCreate(
            title="Cached Course Title!",
            description=None,
            professor_id=1,
            status="DRAFT",
        )

        monkeypatch.setattr(settings.redis, "cache_enabled", True)
        created = await services.create_course(payload)
        first = await services.get_course(created.id)
        second = await services.get_course(created.id)
        assert first.id == second.id
        assert set_calls == 1
        assert get_calls == 2

        get_calls_before_disabled = get_calls
        monkeypatch.setattr(settings.redis, "cache_enabled", False)
        third = await services.get_course(created.id)
        assert third.id == created.id
        assert get_calls == get_calls_before_disabled

    asyncio.run(run())
