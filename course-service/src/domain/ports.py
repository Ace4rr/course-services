from abc import ABC, abstractmethod
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from src.domain.models import CourseEntity, OutboxEvent


class CourseRepository(ABC):
    @abstractmethod
    async def list(
        self,
        offset: int,
        limit: int,
        sort: str | None,
    ) -> tuple[list[CourseEntity], int]:
        raise NotImplementedError

    @abstractmethod
    async def get_by_id(self, course_id: UUID) -> CourseEntity | None:
        raise NotImplementedError

    @abstractmethod
    async def add(self, course: CourseEntity) -> CourseEntity:
        raise NotImplementedError

    @abstractmethod
    async def update(self, course: CourseEntity) -> CourseEntity:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, course_id: UUID) -> bool:
        raise NotImplementedError


class OutboxRepository(ABC):
    @abstractmethod
    async def add(self, event: OutboxEvent) -> OutboxEvent:
        raise NotImplementedError

    @abstractmethod
    async def list_unpublished(self) -> list[OutboxEvent]:
        raise NotImplementedError

    @abstractmethod
    async def mark_published(self, event_id: UUID) -> None:
        raise NotImplementedError


class UnitOfWork(Protocol):
    courses: CourseRepository
    outbox: OutboxRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class ExternalIntegrationPort(ABC):
    @abstractmethod
    async def check_external_health(self) -> bool:
        raise NotImplementedError
