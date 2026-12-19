import functools
from collections.abc import Callable
from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import get_settings
from src.core.use_cases import CourseUseCase
from src.infrastructure.db.session import create_engine_and_session_factory
from src.infrastructure.db.uow import SqlAlchemyUnitOfWork
from src.infrastructure.http.acl import ExternalServiceACL
from src.infrastructure.http.client import ReliableHttpClient
from src.web.middlewares import AppError


bearer_scheme = HTTPBearer(auto_error=False)


@functools.lru_cache
def _get_session_factory() -> async_sessionmaker[AsyncSession]:
    settings = get_settings()
    _engine, session_factory = create_engine_and_session_factory(
        database_url=settings.db.url,
        echo=settings.db.echo,
    )
    return session_factory


def get_course_use_case() -> CourseUseCase:
    return CourseUseCase(
        uow=SqlAlchemyUnitOfWork(session_factory=_get_session_factory())
    )


def get_external_acl() -> ExternalServiceACL:
    settings = get_settings()
    client = ReliableHttpClient(
        base_url=settings.integration.base_url,
        timeout_seconds=settings.integration.timeout_seconds,
        max_retries=settings.integration.max_retries,
        retry_backoff_seconds=settings.integration.retry_backoff_seconds,
        max_concurrency=settings.integration.max_concurrency,
        failure_threshold=settings.integration.circuit_failure_threshold,
        recovery_timeout=settings.integration.circuit_recovery_timeout,
    )
    return ExternalServiceACL(client=client)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if not credentials or not credentials.credentials:
        raise AppError(
            code="TOKEN_MISSING",
            message="Токен отсутствует",
            status_code=401,
        )

    settings = get_settings()
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.auth.jwt_secret,
            algorithms=[settings.auth.jwt_algorithm],
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(
            code="TOKEN_EXPIRED",
            message="Токен истёк",
            status_code=401,
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(
            code="TOKEN_INVALID",
            message="Токен недействителен",
            status_code=401,
        ) from exc

    return payload


def require_roles(*allowed_roles: str) -> Callable[..., Any]:
    async def _check_role(
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        role = user.get("role")
        if role not in allowed_roles:
            raise AppError(
                code="FORBIDDEN",
                message="Недостаточно прав для выполнения операции",
                status_code=403,
            )
        return user

    return _check_role


async def get_idempotency_key(
    idempotency_key: UUID | None = Header(default=None, alias="Idempotency-Key"),
) -> UUID:
    if idempotency_key is None:
        raise AppError(
            code="IDEMPOTENCY_KEY_MISSING",
            message="Заголовок Idempotency-Key обязателен",
            status_code=400,
        )
    return idempotency_key
