from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.exc import StaleDataError

from src.domain.models import (
    ConflictError,
    CourseEntity,
    CourseNotFoundError,
    OutboxEvent,
)
from src.domain.ports import CourseRepository, OutboxRepository
from src.infrastructure.db.models import CourseModel, OutboxEventModel


def _course_to_entity(model: CourseModel) -> CourseEntity:
    return CourseEntity(
        id=model.id,
        title=model.title,
        description=model.description,
        professor_id=model.professor_id,
        status=model.status,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _outbox_to_entity(model: OutboxEventModel) -> OutboxEvent:
    return OutboxEvent(
        id=model.id,
        event_type=model.event_type,
        aggregate_id=model.aggregate_id,
        payload=model.payload,
        created_at=model.created_at,
        published=model.published,
    )


class SqlAlchemyCourseRepository(CourseRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self,
        offset: int,
        limit: int,
        sort: str | None,
    ) -> tuple[list[CourseEntity], int]:
        count_stmt = select(func.count()).select_from(CourseModel)
        total_result = await self._session.execute(count_stmt)
        total = int(total_result.scalar_one())

        stmt = select(CourseModel)
        sort_columns = {
            "created_at": CourseModel.created_at,
            "updated_at": CourseModel.updated_at,
            "title": CourseModel.title,
            "status": CourseModel.status,
        }
        if sort:
            field, _, direction = sort.partition(":")
            column = sort_columns.get(field)
            if column is not None:
                if direction.lower() == "desc":
                    stmt = stmt.order_by(column.desc())
                else:
                    stmt = stmt.order_by(column.asc())

        stmt = stmt.offset(offset).limit(limit)
        rows_result = await self._session.execute(stmt)
        rows = rows_result.scalars().all()
        entities = [_course_to_entity(row) for row in rows]
        return entities, total

    async def get_by_id(self, course_id: UUID) -> CourseEntity | None:
        model = await self._session.get(CourseModel, course_id)
        if model is None:
            return None
        return _course_to_entity(model)

    async def add(self, course: CourseEntity) -> CourseEntity:
        model = CourseModel(
            id=course.id,
            title=course.title,
            description=course.description,
            professor_id=course.professor_id,
            status=course.status,
            version=1,
            created_at=course.created_at,
            updated_at=course.updated_at,
        )
        self._session.add(model)
        await self._session.flush()
        return _course_to_entity(model)

    async def update(self, course: CourseEntity) -> CourseEntity:
        model = await self._session.get(CourseModel, course.id)
        if model is None:
            raise CourseNotFoundError(course.id)
        model.title = course.title
        model.description = course.description
        model.professor_id = course.professor_id
        model.status = course.status
        model.updated_at = course.updated_at
        try:
            await self._session.flush()
        except StaleDataError as exc:
            raise ConflictError("Course was modified concurrently") from exc
        return _course_to_entity(model)

    async def delete(self, course_id: UUID) -> bool:
        model = await self._session.get(CourseModel, course_id)
        if model is None:
            return False
        await self._session.delete(model)
        await self._session.flush()
        return True

    async def list_with_modules(self) -> list[CourseModel]:
        stmt = select(CourseModel).options(selectinload(CourseModel.modules))
        result = await self._session.execute(stmt)
        return list(result.scalars().all())


class SqlAlchemyOutboxRepository(OutboxRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, event: OutboxEvent) -> OutboxEvent:
        model = OutboxEventModel(
            id=event.id,
            event_type=event.event_type,
            aggregate_id=event.aggregate_id,
            payload=event.payload,
            created_at=event.created_at,
            published=event.published,
        )
        self._session.add(model)
        await self._session.flush()
        return _outbox_to_entity(model)

    async def list_unpublished(self) -> list[OutboxEvent]:
        stmt = select(OutboxEventModel).where(OutboxEventModel.published.is_(False))
        result = await self._session.execute(stmt)
        rows = result.scalars().all()
        return [_outbox_to_entity(row) for row in rows]

    async def mark_published(self, event_id: UUID) -> None:
        model = await self._session.get(OutboxEventModel, event_id)
        if model is not None:
            model.published = True
            await self._session.flush()
