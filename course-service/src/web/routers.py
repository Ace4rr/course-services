import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from src.core.services import (
    create_course,
    delete_course,
    get_course,
    get_service_info,
    list_courses,
    replace_course,
    update_course,
)
from src.core.dependencies import get_current_user, get_idempotency_key, require_roles
from src.web.lifespans import lifespan_service_router
from src.web.schemas import Course, CourseCreate, Courses, CourseUpdate, ServiceInfo


logger = logging.getLogger(__name__)

service_router = APIRouter(
    prefix="/service",
    lifespan=lifespan_service_router,
    tags=["service"],
)

courses_router = APIRouter(
    prefix="/api/v1/courses",
    tags=["courses"],
)


@service_router.get(
    "/",
    description="Service info route",
    response_model=ServiceInfo,
    status_code=200,
)
def info() -> ServiceInfo:
    return get_service_info()


@courses_router.get("", response_model=Courses, status_code=200)
async def get_courses_route(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=10, ge=1, le=100),
    sort: str | None = Query(default=None),
    _user: dict[str, object] = Depends(get_current_user),
) -> Courses:
    return await list_courses(offset=offset, limit=limit, sort=sort)


@courses_router.post("", response_model=Course, status_code=201)
async def create_course_route(
    payload: CourseCreate,
    _idempotency_key: UUID = Depends(get_idempotency_key),
    _user: dict[str, object] = Depends(require_roles("admin")),
) -> Course:
    return await create_course(payload)


@courses_router.get("/{course_id}", response_model=Course, status_code=200)
async def get_course_route(
    course_id: UUID,
    _user: dict[str, object] = Depends(get_current_user),
) -> Course:
    return await get_course(course_id)


@courses_router.patch("/{course_id}", response_model=Course, status_code=200)
async def patch_course_route(
    course_id: UUID,
    payload: CourseUpdate,
    _user: dict[str, object] = Depends(require_roles("professor", "admin")),
) -> Course:
    return await update_course(course_id, payload)


@courses_router.put("/{course_id}", response_model=Course, status_code=200)
async def put_course_route(
    course_id: UUID,
    payload: CourseCreate,
    _user: dict[str, object] = Depends(require_roles("admin")),
) -> Course:
    return await replace_course(course_id, payload)


@courses_router.delete("/{course_id}", status_code=204)
async def delete_course_route(
    course_id: UUID,
    _user: dict[str, object] = Depends(require_roles("admin")),
) -> Response:
    await delete_course(course_id)
    return Response(status_code=204)