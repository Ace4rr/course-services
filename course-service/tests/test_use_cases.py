import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from src.core.use_cases import CourseUseCase

from src.domain.models import CourseEntity, CourseNotFoundError, OutboxEvent
from src.infrastructure.in_memory import InMemoryUnitOfWork

pytestmark = pytest.mark.unit


def test_create_and_get_course_writes_outbox() -> None:
    async def run() -> None:
        uow = InMemoryUnitOfWork()
        use_case = CourseUseCase(uow=uow)

        created = await use_case.create_course(
            title="Algorithms and Data Structures",
            description=None,
            professor_id=10,
            status="DRAFT",
        )
        fetched = await use_case.get_course(course_id=created.id)
        assert fetched.id == created.id
        assert fetched.title == "Algorithms and Data Structures"
        assert fetched.professor_id == 10
        assert fetched.status == "DRAFT"

        events = await uow.outbox.list_unpublished()
        assert len(events) == 1
        assert events[0].event_type == "course.created"
        assert events[0].aggregate_id == created.id
        assert events[0].published is False

    asyncio.run(run())


def test_list_courses_pagination_and_sort() -> None:
    async def run() -> None:
        uow = InMemoryUnitOfWork()
        use_case = CourseUseCase(uow=uow)

        await use_case.create_course(
            title="Alpha Course Title",
            description=None,
            professor_id=1,
            status="DRAFT",
        )
        await use_case.create_course(
            title="Zulu Course Title!",
            description=None,
            professor_id=2,
            status="PUBLISHED",
        )

        items, total = await use_case.list_courses(
            offset=0,
            limit=1,
            sort="title:desc",
        )
        assert total == 2
        assert len(items) == 1
        assert items[0].title == "Zulu Course Title!"

    asyncio.run(run())


def test_update_and_replace_course() -> None:
    async def run() -> None:
        uow = InMemoryUnitOfWork()
        use_case = CourseUseCase(uow=uow)

        created = await use_case.create_course(
            title="Initial Course Name",
            description=None,
            professor_id=7,
            status="DRAFT",
        )

        updated = await use_case.update_course(
            course_id=created.id,
            title=None,
            description=None,
            professor_id=None,
            status="PUBLISHED",
            fields_set={"status"},
        )
        assert updated.title == "Initial Course Name"
        assert updated.professor_id == 7
        assert updated.status == "PUBLISHED"

        replaced = await use_case.replace_course(
            course_id=created.id,
            title="Replaced Course Name",
            description=None,
            professor_id=None,
            status="ARCHIVED",
        )
        assert replaced.id == created.id
        assert replaced.created_at == created.created_at
        assert replaced.title == "Replaced Course Name"
        assert replaced.professor_id is None
        assert replaced.status == "ARCHIVED"

        events = await uow.outbox.list_unpublished()
        assert [event.event_type for event in events] == [
            "course.created",
            "course.updated",
            "course.replaced",
        ]

    asyncio.run(run())


def test_delete_course_and_not_found() -> None:
    async def run() -> None:
        uow = InMemoryUnitOfWork()
        use_case = CourseUseCase(uow=uow)

        created = await use_case.create_course(
            title="Temporary Course Name",
            description=None,
            professor_id=3,
            status="DRAFT",
        )
        await use_case.delete_course(course_id=created.id)

        with pytest.raises(CourseNotFoundError):
            await use_case.get_course(course_id=created.id)

        events = await uow.outbox.list_unpublished()
        assert [event.event_type for event in events] == [
            "course.created",
            "course.deleted",
        ]

    asyncio.run(run())


def test_uow_rollback_reverts_course_and_outbox() -> None:
    async def run() -> None:
        uow = InMemoryUnitOfWork()
        now = datetime.now(timezone.utc)
        course = CourseEntity(
            id=uuid4(),
            title="Rolled Back Course",
            description=None,
            professor_id=1,
            status="DRAFT",
            created_at=now,
            updated_at=now,
        )
        event = OutboxEvent(
            id=uuid4(),
            event_type="course.created",
            aggregate_id=course.id,
            payload={"title": course.title, "status": course.status},
            created_at=now,
            published=False,
        )

        with pytest.raises(RuntimeError):
            async with uow:
                await uow.courses.add(course)
                await uow.outbox.add(event)
                raise RuntimeError("boom")

        items, total = await uow.courses.list(offset=0, limit=10, sort=None)
        assert items == []
        assert total == 0
        assert await uow.outbox.list_unpublished() == []

    asyncio.run(run())
