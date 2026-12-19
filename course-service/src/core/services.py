import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID, uuid4

from src.core.config import get_settings
from src.infrastructure.redis_client import redis_adapter
from src.web.middlewares import AppError
from src.web.schemas import (
    Course,
    CourseCreate,
    Courses,
    CourseUpdate,
    Pagination,
    ServiceInfo,
)


logger = logging.getLogger(__name__)

_courses: dict[UUID, Course] = {}
_lock = asyncio.Lock()

_LIST_VERSION_KEY = "courses:list_version"


def _course_key(course_id: UUID) -> str:
    return f"course:{course_id}"


async def _get_list_version() -> str:
    version = await redis_adapter.get(_LIST_VERSION_KEY)
    return version or "1"


async def _invalidate_course_cache(course_id: UUID | None = None) -> None:
    if not get_settings().redis.cache_enabled:
        return
    if course_id is not None:
        await redis_adapter.delete(_course_key(course_id))
    await redis_adapter.incr(_LIST_VERSION_KEY)


def get_service_info() -> ServiceInfo:
    return ServiceInfo()


async def list_courses(
    offset: int = 0,
    limit: int = 10,
    sort: str | None = None,
) -> Courses:
    settings = get_settings()
    cache_key: str | None = None

    if settings.redis.cache_enabled:
        version = await _get_list_version()
        cache_key = f"courses:v{version}:{offset}:{limit}:{sort or 'none'}"
        cached = await redis_adapter.get(cache_key)
        if cached is not None:
            logger.debug("Cache HIT for %s", cache_key)
            return Courses.model_validate_json(cached)
        logger.debug("Cache MISS for %s", cache_key)

    async with _lock:
        items = list(_courses.values())

    if sort:
        field, _, direction = sort.partition(":")
        reverse = direction.lower() == "desc"
        if field in {"created_at", "updated_at", "title", "status"}:
            items.sort(key=lambda c: getattr(c, field), reverse=reverse)

    total = len(items)
    sliced = items[offset : offset + limit]
    result = Courses(
        data=sliced,
        pagination=Pagination(offset=offset, limit=limit, total=total),
    )

    if cache_key is not None:
        await redis_adapter.set(
            cache_key,
            result.model_dump_json(),
            ttl=settings.redis.list_cache_ttl,
        )
    return result


async def create_course(payload: CourseCreate) -> Course:
    now = datetime.now(timezone.utc)
    course = Course(
        id=uuid4(),
        created_at=now,
        updated_at=now,
        **payload.model_dump(),
    )
    async with _lock:
        _courses[course.id] = course

    await _invalidate_course_cache()
    return course


async def get_course(course_id: UUID) -> Course:
    settings = get_settings()
    key = _course_key(course_id)

    if settings.redis.cache_enabled:
        cached = await redis_adapter.get(key)
        if cached is not None:
            logger.debug("Cache HIT for %s", key)
            return Course.model_validate_json(cached)
        logger.debug("Cache MISS for %s", key)

    async with _lock:
        course = _courses.get(course_id)

    if course is None:
        raise AppError(
            code="COURSE_NOT_FOUND",
            message="Курс не существует",
            status_code=404,
        )

    if settings.redis.cache_enabled:
        await redis_adapter.set(
            key,
            course.model_dump_json(),
            ttl=settings.redis.course_cache_ttl,
        )
    return course


async def update_course(course_id: UUID, payload: CourseUpdate) -> Course:
    async with _lock:
        existing = _courses.get(course_id)
        if existing is None:
            raise AppError(
                code="COURSE_NOT_FOUND",
                message="Курс не существует",
                status_code=404,
            )
        update_data = payload.model_dump(exclude_unset=True)
        update_data["updated_at"] = datetime.now(timezone.utc)
        updated = existing.model_copy(update=update_data)
        _courses[course_id] = updated

    await _invalidate_course_cache(course_id)
    return updated


async def replace_course(course_id: UUID, payload: CourseCreate) -> Course:
    async with _lock:
        existing = _courses.get(course_id)
        if existing is None:
            raise AppError(
                code="COURSE_NOT_FOUND",
                message="Курс не существует",
                status_code=404,
            )
        replaced = Course(
            id=existing.id,
            created_at=existing.created_at,
            updated_at=datetime.now(timezone.utc),
            **payload.model_dump(),
        )
        _courses[course_id] = replaced

    await _invalidate_course_cache(course_id)
    return replaced


async def delete_course(course_id: UUID) -> None:
    async with _lock:
        if course_id not in _courses:
            raise AppError(
                code="COURSE_NOT_FOUND",
                message="Курс не существует",
                status_code=404,
            )
        del _courses[course_id]

    await _invalidate_course_cache(course_id)
