from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError

from src.core.config import Settings
from src.domain.models import ConflictError, CourseNotFoundError
from src.web.middlewares import (
    AppError,
    app_error_handler,
    conflict_error_handler,
    course_not_found_handler,
    db_error_handler,
    rate_limit_middleware,
    request_id_middleware,
    unhandled_error_handler,
    validation_error_handler,
)


def create_app(
    settings: Settings,
    routers: tuple[APIRouter, ...],
    **params: object,
) -> FastAPI:
    app_params = {**settings.app.model_dump(), **params}
    app = FastAPI(**app_params)
    app.middleware("http")(rate_limit_middleware)
    app.middleware("http")(request_id_middleware)
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(CourseNotFoundError, course_not_found_handler)
    app.add_exception_handler(ConflictError, conflict_error_handler)
    app.add_exception_handler(SQLAlchemyError, db_error_handler)
    app.add_exception_handler(OSError, db_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
    for router in routers:
        app.include_router(router)
    return app
