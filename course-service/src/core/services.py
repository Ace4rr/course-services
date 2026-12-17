import asyncio
from datetime import datetime, timezone
from uuid import UUID, uuid4

from src.web.middlewares import AppError
from src.web.schemas import (
    Course,
    CourseCreate,
    Courses,
    CourseUpdate,
    Pagination,
    ServiceInfo,
)


_courses: dict[UUID, Course] = {}
_lock = asyncio.Lock()


def get_service_info() -> ServiceInfo:
    return ServiceInfo()


async def list_courses(
    offset: int = 0,
    limit: int = 10,
    sort: str | None = None,
) -> Courses:
    async with _lock:
        items = list(_courses.values())

    if sort:
        field, _, direction = sort.partition(":")
        reverse = direction.lower() == "desc"
        if field in {"created_at", "updated_at", "title", "status"}:
            items.sort(key=lambda c: getattr(c, field), reverse=reverse)

    total = len(items)
    sliced = items[offset : offset + limit]
    return Courses(
        data=sliced,
        pagination=Pagination(offset=offset, limit=limit, total=total),
    )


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
    return course


async def get_course(course_id: UUID) -> Course:
    async with _lock:
        course = _courses.get(course_id)
    if course is None:
        raise AppError(
            code="COURSE_NOT_FOUND",
            message="Курс не существует",
            status_code=404,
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