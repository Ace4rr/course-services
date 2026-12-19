import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from src.core.config import get_settings
from src.core.dependencies import (
    get_course_use_case,
    get_current_user,
    get_idempotency_key,
    require_roles,
)
from src.core.services import get_service_info
from src.core.use_cases import CourseUseCase
from src.domain.models import CourseEntity
from src.infrastructure.redis_client import redis_adapter
from src.web.lifespans import lifespan_service_router
from src.web.middlewares import AppError
from src.web.schemas import (
    Course,
    CourseCreate,
    Courses,
    CourseStatus,
    CourseUpdate,
    ErrorResponse,
    Pagination,
    ServiceInfo,
)


logger = logging.getLogger(__name__)
_idempotency_store: dict[str, str] = {}

service_router = APIRouter(
    prefix="/service",
    lifespan=lifespan_service_router,
    tags=["service"],
)

courses_router = APIRouter(
    prefix="/api/v1/courses",
    tags=["courses"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)


def _user_allowed_course_ids(user: dict[str, object]) -> set[str]:
    raw = user.get("courses")
    if isinstance(raw, list):
        return {str(item) for item in raw}
    return set()


def _to_course_schema(entity: CourseEntity) -> Course:
    return Course(
        id=entity.id,
        title=entity.title,
        description=entity.description,
        professor_id=entity.professor_id,
        status=CourseStatus(entity.status),
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


@service_router.get(
    "/",
    description="Service info route",
    response_model=ServiceInfo,
    status_code=200,
)
async def info(
    use_case: CourseUseCase = Depends(get_course_use_case),
) -> ServiceInfo:
    await use_case.list_courses(offset=0, limit=1)
    return get_service_info()


@courses_router.get("", response_model=Courses, status_code=200)
async def get_courses_route(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=10, ge=1, le=100),
    sort: str | None = Query(default=None),
    use_case: CourseUseCase = Depends(get_course_use_case),
    user: dict[str, object] = Depends(get_current_user),
) -> Courses:
    items, total = await use_case.list_courses(
        offset=offset,
        limit=limit,
        sort=sort,
    )
    if user.get("role") == "student":
        allowed_ids = _user_allowed_course_ids(user)
        items = [item for item in items if str(item.id) in allowed_ids]
        total = len(items)
    return Courses(
        data=[_to_course_schema(item) for item in items],
        pagination=Pagination(offset=offset, limit=limit, total=total),
    )


@courses_router.post("", response_model=Course, status_code=201)
async def create_course_route(
    payload: CourseCreate,
    use_case: CourseUseCase = Depends(get_course_use_case),
    idempotency_key: UUID = Depends(get_idempotency_key),
    _user: dict[str, object] = Depends(require_roles("admin")),
) -> Course:
    cache_key = f"idempotency:create_course:{idempotency_key}"
    cached = await redis_adapter.get(cache_key)
    if cached is None:
        cached = _idempotency_store.get(cache_key)
    if cached is not None:
        return Course.model_validate_json(cached)

    created = await use_case.create_course(
        title=payload.title,
        description=payload.description,
        professor_id=payload.professor_id,
        status=payload.status.value,
    )
    schema = _to_course_schema(created)
    serialized = schema.model_dump_json()
    _idempotency_store[cache_key] = serialized
    await redis_adapter.set(
        cache_key,
        serialized,
        ttl=get_settings().redis.idempotency_ttl,
    )
    return schema


@courses_router.get("/{course_id}", response_model=Course, status_code=200)
async def get_course_route(
    course_id: UUID,
    use_case: CourseUseCase = Depends(get_course_use_case),
    user: dict[str, object] = Depends(get_current_user),
) -> Course:
    if (
        user.get("role") == "student"
        and str(course_id) not in _user_allowed_course_ids(user)
    ):
        raise AppError(
            code="FORBIDDEN",
            message="Нет доступа к этому курсу",
            status_code=403,
        )
    course = await use_case.get_course(course_id=course_id)
    return _to_course_schema(course)


@courses_router.patch("/{course_id}", response_model=Course, status_code=200)
async def patch_course_route(
    course_id: UUID,
    payload: CourseUpdate,
    use_case: CourseUseCase = Depends(get_course_use_case),
    user: dict[str, object] = Depends(require_roles("professor", "admin")),
) -> Course:
    if user.get("role") == "professor":
        existing = await use_case.get_course(course_id=course_id)
        is_owner = existing.professor_id is not None and str(
            existing.professor_id
        ) == str(user.get("sub"))
        in_courses = str(course_id) in _user_allowed_course_ids(user)
        if not is_owner and not in_courses:
            raise AppError(
                code="FORBIDDEN",
                message="Недостаточно прав для редактирования чужого курса",
                status_code=403,
            )
    updated = await use_case.update_course(
        course_id=course_id,
        title=payload.title,
        description=payload.description,
        professor_id=payload.professor_id,
        status=payload.status.value if payload.status is not None else None,
        fields_set=set(payload.model_fields_set),
    )
    return _to_course_schema(updated)


@courses_router.put("/{course_id}", response_model=Course, status_code=200)
async def put_course_route(
    course_id: UUID,
    payload: CourseCreate,
    use_case: CourseUseCase = Depends(get_course_use_case),
    _user: dict[str, object] = Depends(require_roles("admin")),
) -> Course:
    replaced = await use_case.replace_course(
        course_id=course_id,
        title=payload.title,
        description=payload.description,
        professor_id=payload.professor_id,
        status=payload.status.value,
    )
    return _to_course_schema(replaced)


@courses_router.delete("/{course_id}", status_code=204)
async def delete_course_route(
    course_id: UUID,
    use_case: CourseUseCase = Depends(get_course_use_case),
    _user: dict[str, object] = Depends(require_roles("admin")),
) -> Response:
    await use_case.delete_course(course_id=course_id)
    return Response(status_code=204)

