from types import TracebackType
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from src.domain.models import ConflictError
from src.domain.ports import CourseRepository, OutboxRepository
from src.infrastructure.db.repositories import (
    SqlAlchemyCourseRepository,
    SqlAlchemyOutboxRepository,
)


class SqlAlchemyUnitOfWork:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self.courses: CourseRepository
        self.outbox: OutboxRepository

    async def __aenter__(self) -> Self:
        self._session = self._session_factory()
        self.courses = SqlAlchemyCourseRepository(self._session)
        self.outbox = SqlAlchemyOutboxRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is not None:
                await self.rollback()
        finally:
            if self._session is not None:
                await self._session.close()

    async def commit(self) -> None:
        assert self._session is not None
        try:
            await self._session.commit()
        except StaleDataError as exc:
            raise ConflictError("Course was modified concurrently") from exc

    async def rollback(self) -> None:
        assert self._session is not None
        await self._session.rollback()
