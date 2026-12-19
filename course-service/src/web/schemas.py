from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BaseSchemaModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        validate_assignment=True,
        populate_by_name=True,
    )


class ServiceInfo(BaseSchemaModel):
    healthy: bool = True


class CourseStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    COMPLETED = "COMPLETED"
    ARCHIVED = "ARCHIVED"


class CourseCreate(BaseSchemaModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=16, max_length=256)
    description: str | None = Field(default=None, min_length=64, max_length=2048)
    professor_id: int | None = Field(default=None, gt=0)
    status: CourseStatus = CourseStatus.DRAFT


class CourseUpdate(BaseSchemaModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=16, max_length=256)
    description: str | None = Field(default=None, min_length=64, max_length=2048)
    professor_id: int | None = Field(default=None, gt=0)
    status: CourseStatus | None = None


class Course(CourseCreate):
    id: UUID
    created_at: datetime
    updated_at: datetime


class Pagination(BaseSchemaModel):
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    total: int = Field(ge=0)


class Courses(BaseSchemaModel):
    data: list[Course]
    pagination: Pagination


class ErrorDetail(BaseSchemaModel):
    code: str
    message: str
    status: int
    path: str
    request_id: str


class ErrorResponse(BaseSchemaModel):
    error: ErrorDetail
