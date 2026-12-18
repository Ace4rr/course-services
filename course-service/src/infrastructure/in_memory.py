import asyncio
import copy
from types import TracebackType
from typing import Self
from uuid import UUID

from src.domain.models import CourseEntity, OutboxEvent
from src.domain.ports import CourseRepository, OutboxRepository


class InMemoryCourseRepository(CourseRepository):
    def __init__(self, storage: dict[UUID, CourseEntity]) -> None:
        self._storage = storage

    async def list(
        self,
        offset: int,
        limit: int,
        sort: str | None,
    ) -> tuple[list[CourseEntity], int]:
        items = list(self._storage.values())
        if sort:
            field, _, direction = sort.partition(":")
            reverse = direction.lower() == "desc"
            if field in {"created_at", "updated_at", "title", "status"}:
                items.sort(key=lambda course: getattr(course, field), reverse=reverse)
        total = len(items)
        sliced = items[offset : offset + limit]
        return sliced, total

    async def get_by_id(self, course_id: UUID) -> CourseEntity | None:
        return self._storage.get(course_id)

    async def add(self, course: CourseEntity) -> CourseEntity:
        self._storage[course.id] = course
        return course

    async def update(self, course: CourseEntity) -> CourseEntity:
        self._storage[course.id] = course
        return course

    async def delete(self, course_id: UUID) -> bool:
        if course_id not in self._storage:
            return False
        del self._storage[course_id]
        return True


class InMemoryOutboxRepository(OutboxRepository):
    def __init__(self, storage: list[OutboxEvent]) -> None:
        self._storage = storage

    async def add(self, event: OutboxEvent) -> OutboxEvent:
        self._storage.append(event)
        return event

    async def list_unpublished(self) -> list[OutboxEvent]:
        return [event for event in self._storage if not event.published]

    async def mark_published(self, event_id: UUID) -> None:
        for event in self._storage:
            if event.id == event_id:
                event.published = True
                return


class InMemoryUnitOfWork:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._courses_data: dict[UUID, CourseEntity] = {}
        self._outbox_data: list[OutboxEvent] = []
        self._courses_snapshot: dict[UUID, CourseEntity] = {}
        self._outbox_snapshot: list[OutboxEvent] = []
        self._committed: bool = False
        self.courses: CourseRepository = InMemoryCourseRepository(self._courses_data)
        self.outbox: OutboxRepository = InMemoryOutboxRepository(self._outbox_data)

    async def __aenter__(self) -> Self:
        await self._lock.acquire()
        self._courses_snapshot = copy.deepcopy(self._courses_data)
        self._outbox_snapshot = copy.deepcopy(self._outbox_data)
        self._committed = False
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is not None or not self._committed:
                await self.rollback()
        finally:
            self._lock.release()

    async def commit(self) -> None:
        self._committed = True

    async def rollback(self) -> None:
        self._courses_data.clear()
        self._courses_data.update(self._courses_snapshot)
        self._outbox_data.clear()
        self._outbox_data.extend(self._outbox_snapshot)
