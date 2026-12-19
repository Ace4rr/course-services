import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import event, inspect, select

from src.core.use_cases import CourseUseCase
from src.domain.models import (
    ConflictError,
    CourseEntity,
    CourseNotFoundError,
    OutboxEvent,
)
from src.infrastructure.db.models import Base, CourseModel, ModuleModel
from src.infrastructure.db.repositories import SqlAlchemyCourseRepository
from src.infrastructure.db.session import create_engine_and_session_factory
from src.infrastructure.db.uow import SqlAlchemyUnitOfWork

pytestmark = pytest.mark.integration


async def _create_memory_db():
    engine, session_factory = create_engine_and_session_factory(
        database_url="sqlite+aiosqlite:///:memory:",
        echo=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, session_factory


def test_sqlalchemy_uow_crud_and_outbox() -> None:
    async def run() -> None:
        engine, session_factory = await _create_memory_db()
        try:
            uow = SqlAlchemyUnitOfWork(session_factory=session_factory)
            use_case = CourseUseCase(uow=uow)

            created = await use_case.create_course(
                title="Databases and SQLAlchemy",
                description=None,
                professor_id=5,
                status="DRAFT",
            )
            fetched = await use_case.get_course(course_id=created.id)
            assert fetched.id == created.id
            assert fetched.title == "Databases and SQLAlchemy"

            second = await use_case.create_course(
                title="Alpha Course Name",
                description=None,
                professor_id=6,
                status="PUBLISHED",
            )
            items, total = await use_case.list_courses(
                offset=0,
                limit=1,
                sort="title:asc",
            )
            assert total == 2
            assert len(items) == 1
            assert items[0].id == second.id

            updated = await use_case.update_course(
                course_id=created.id,
                title=None,
                description=None,
                professor_id=None,
                status="PUBLISHED",
                fields_set={"status"},
            )
            assert updated.title == "Databases and SQLAlchemy"
            assert updated.status == "PUBLISHED"

            replaced = await use_case.replace_course(
                course_id=created.id,
                title="Replaced DB Course Title",
                description=None,
                professor_id=None,
                status="ARCHIVED",
            )
            assert replaced.title == "Replaced DB Course Title"
            assert replaced.professor_id is None
            assert replaced.status == "ARCHIVED"

            await use_case.delete_course(course_id=created.id)
            with pytest.raises(CourseNotFoundError):
                await use_case.get_course(course_id=created.id)

            async with SqlAlchemyUnitOfWork(
                session_factory=session_factory
            ) as read_uow:
                events = await read_uow.outbox.list_unpublished()
                assert [event.event_type for event in events] == [
                    "course.created",
                    "course.created",
                    "course.updated",
                    "course.replaced",
                    "course.deleted",
                ]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_sqlalchemy_uow_rollback() -> None:
    async def run() -> None:
        engine, session_factory = await _create_memory_db()
        try:
            now = datetime.now(timezone.utc)
            course = CourseEntity(
                id=uuid4(),
                title="Rollback SQLAlchemy Course",
                description=None,
                professor_id=1,
                status="DRAFT",
                created_at=now,
                updated_at=now,
            )
            outbox_event = OutboxEvent(
                id=uuid4(),
                event_type="course.created",
                aggregate_id=course.id,
                payload={"title": course.title, "status": course.status},
                created_at=now,
                published=False,
            )

            with pytest.raises(RuntimeError):
                async with SqlAlchemyUnitOfWork(session_factory=session_factory) as uow:
                    await uow.courses.add(course)
                    await uow.outbox.add(outbox_event)
                    raise RuntimeError("boom")

            async with SqlAlchemyUnitOfWork(
                session_factory=session_factory
            ) as check_uow:
                items, total = await check_uow.courses.list(
                    offset=0,
                    limit=10,
                    sort=None,
                )
                assert items == []
                assert total == 0
                assert await check_uow.outbox.list_unpublished() == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_stale_data_error_maps_to_conflict_error() -> None:
    async def run() -> None:
        engine, session_factory = await _create_memory_db()
        try:
            uow = SqlAlchemyUnitOfWork(session_factory=session_factory)
            use_case = CourseUseCase(uow=uow)
            created = await use_case.create_course(
                title="Concurrent Update Course",
                description=None,
                professor_id=1,
                status="DRAFT",
            )

            uow2 = SqlAlchemyUnitOfWork(session_factory=session_factory)
            async with uow2:
                assert uow2._session is not None
                c2 = await uow2._session.get(CourseModel, created.id)
                assert c2 is not None

                async with session_factory() as s1:
                    c1 = await s1.get(CourseModel, created.id)
                    assert c1 is not None
                    c1.title = "First Update Title"
                    await s1.commit()

                c2.title = "Second Update Title"
                with pytest.raises(ConflictError):
                    await uow2.commit()
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_n_plus_one_detection_and_fix() -> None:
    async def run() -> None:
        engine, session_factory = await _create_memory_db()
        try:
            now = datetime.now(timezone.utc)
            async with session_factory() as seed_session:
                for idx in range(3):
                    course_id = uuid4()
                    course = CourseModel(
                        id=course_id,
                        title=f"Course Number {idx} Title",
                        description=None,
                        professor_id=1,
                        status="DRAFT",
                        version=1,
                        created_at=now,
                        updated_at=now,
                    )
                    seed_session.add(course)
                    for pos in range(2):
                        module = ModuleModel(
                            id=uuid4(),
                            course_id=course_id,
                            title=f"Module {pos}",
                            position=pos,
                        )
                        seed_session.add(module)
                await seed_session.commit()

            select_count = 0

            def _count_select(
                conn,
                cursor,
                statement,
                parameters,
                context,
                executemany,
            ) -> None:
                nonlocal select_count
                if statement.lstrip().upper().startswith("SELECT"):
                    select_count += 1

            event.listen(engine.sync_engine, "before_cursor_execute", _count_select)
            try:
                async with session_factory() as lazy_session:
                    result = await lazy_session.execute(select(CourseModel))
                    courses = list(result.scalars().all())
                    assert len(courses) == 3
                    assert "modules" in inspect(courses[0]).unloaded
                    for course in courses:
                        modules = await course.awaitable_attrs.modules
                        assert len(modules) == 2
                assert select_count == 4

                select_count = 0
                async with session_factory() as eager_session:
                    repo = SqlAlchemyCourseRepository(eager_session)
                    courses = await repo.list_with_modules()
                    assert len(courses) == 3
                    for course in courses:
                        assert "modules" not in inspect(course).unloaded
                        assert len(course.modules) == 2
                assert select_count == 2
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", _count_select)
        finally:
            await engine.dispose()

    asyncio.run(run())
