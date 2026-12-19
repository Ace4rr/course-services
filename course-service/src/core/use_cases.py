from datetime import datetime, timezone
from uuid import UUID, uuid4

from src.domain.models import CourseEntity, CourseNotFoundError, OutboxEvent
from src.domain.ports import UnitOfWork


class CourseUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def list_courses(
        self,
        offset: int = 0,
        limit: int = 10,
        sort: str | None = None,
    ) -> tuple[list[CourseEntity], int]:
        async with self.uow:
            items, total = await self.uow.courses.list(
                offset=offset,
                limit=limit,
                sort=sort,
            )
            await self.uow.commit()
            return items, total

    async def get_course(self, course_id: UUID) -> CourseEntity:
        async with self.uow:
            course = await self.uow.courses.get_by_id(course_id)
            if course is None:
                raise CourseNotFoundError(course_id)
            await self.uow.commit()
            return course

    async def create_course(
        self,
        title: str,
        description: str | None,
        professor_id: int | None,
        status: str,
    ) -> CourseEntity:
        now = datetime.now(timezone.utc)
        course = CourseEntity(
            id=uuid4(),
            title=title,
            description=description,
            professor_id=professor_id,
            status=status,
            created_at=now,
            updated_at=now,
        )
        event = OutboxEvent(
            id=uuid4(),
            event_type="course.created",
            aggregate_id=course.id,
            payload={
                "title": course.title,
                "status": course.status,
            },
            created_at=now,
            published=False,
        )
        async with self.uow:
            saved = await self.uow.courses.add(course)
            await self.uow.outbox.add(event)
            await self.uow.commit()
            return saved

    async def update_course(
        self,
        course_id: UUID,
        title: str | None,
        description: str | None,
        professor_id: int | None,
        status: str | None,
        fields_set: set[str],
    ) -> CourseEntity:
        now = datetime.now(timezone.utc)
        async with self.uow:
            existing = await self.uow.courses.get_by_id(course_id)
            if existing is None:
                raise CourseNotFoundError(course_id)

            new_title = (
                title if "title" in fields_set and title is not None else existing.title
            )
            new_description = (
                description if "description" in fields_set else existing.description
            )
            new_professor_id = (
                professor_id if "professor_id" in fields_set else existing.professor_id
            )
            new_status = (
                status
                if "status" in fields_set and status is not None
                else existing.status
            )

            updated = CourseEntity(
                id=existing.id,
                title=new_title,
                description=new_description,
                professor_id=new_professor_id,
                status=new_status,
                created_at=existing.created_at,
                updated_at=now,
            )
            saved = await self.uow.courses.update(updated)
            event = OutboxEvent(
                id=uuid4(),
                event_type="course.updated",
                aggregate_id=saved.id,
                payload={
                    "title": saved.title,
                    "status": saved.status,
                },
                created_at=now,
                published=False,
            )
            await self.uow.outbox.add(event)
            await self.uow.commit()
            return saved

    async def replace_course(
        self,
        course_id: UUID,
        title: str,
        description: str | None,
        professor_id: int | None,
        status: str,
    ) -> CourseEntity:
        now = datetime.now(timezone.utc)
        async with self.uow:
            existing = await self.uow.courses.get_by_id(course_id)
            if existing is None:
                raise CourseNotFoundError(course_id)

            replaced = CourseEntity(
                id=existing.id,
                title=title,
                description=description,
                professor_id=professor_id,
                status=status,
                created_at=existing.created_at,
                updated_at=now,
            )
            saved = await self.uow.courses.update(replaced)
            event = OutboxEvent(
                id=uuid4(),
                event_type="course.replaced",
                aggregate_id=saved.id,
                payload={
                    "title": saved.title,
                    "status": saved.status,
                },
                created_at=now,
                published=False,
            )
            await self.uow.outbox.add(event)
            await self.uow.commit()
            return saved

    async def delete_course(self, course_id: UUID) -> None:
        now = datetime.now(timezone.utc)
        async with self.uow:
            deleted = await self.uow.courses.delete(course_id)
            if not deleted:
                raise CourseNotFoundError(course_id)

            event = OutboxEvent(
                id=uuid4(),
                event_type="course.deleted",
                aggregate_id=course_id,
                payload={
                    "course_id": str(course_id),
                },
                created_at=now,
                published=False,
            )
            await self.uow.outbox.add(event)
            await self.uow.commit()
