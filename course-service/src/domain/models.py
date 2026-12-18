from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID


class CourseNotFoundError(Exception):
    def __init__(self, course_id: UUID) -> None:
        self.course_id = course_id
        super().__init__(f"Course {course_id} not found")


class ConflictError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


@dataclass
class CourseEntity:
    id: UUID
    title: str
    description: str | None
    professor_id: int | None
    status: str
    created_at: datetime
    updated_at: datetime


@dataclass
class OutboxEvent:
    id: UUID
    event_type: str
    aggregate_id: UUID
    payload: dict[str, Any]
    created_at: datetime
    published: bool = False
