import asyncio
import time

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from src.core.config import get_settings
from src.core.dependencies import get_course_use_case
from src.core.use_cases import CourseUseCase
from src.infrastructure.in_memory import InMemoryUnitOfWork
from src.web import routers
from src.web.app import create_app
from src.web.routers import courses_router

pytestmark = pytest.mark.unit


def _make_token(
    sub: str,
    role: str,
    courses: list[str] | None = None,
) -> str:
    settings = get_settings()
    payload: dict[str, object] = {
        "sub": sub,
        "role": role,
        "exp": int(time.time()) + 3600,
    }
    if courses is not None:
        payload["courses"] = courses
    return jwt.encode(
        payload,
        settings.auth.jwt_secret,
        algorithm=settings.auth.jwt_algorithm,
    )


def _setup_client() -> tuple[TestClient, CourseUseCase]:
    settings = get_settings()
    use_case = CourseUseCase(uow=InMemoryUnitOfWork())
    app = create_app(settings=settings, routers=(courses_router,))
    app.dependency_overrides[get_course_use_case] = lambda: use_case
    return TestClient(app), use_case


def test_professor_can_patch_own_course_and_forbidden_on_other() -> None:
    client, use_case = _setup_client()
    own = asyncio.run(
        use_case.create_course(
            title="Professor Own Course",
            description=None,
            professor_id=10,
            status="DRAFT",
        )
    )
    other = asyncio.run(
        use_case.create_course(
            title="Another Professor Course",
            description=None,
            professor_id=20,
            status="DRAFT",
        )
    )
    token = _make_token(sub="10", role="professor")
    headers = {"Authorization": f"Bearer {token}"}

    allowed = client.patch(
        f"/api/v1/courses/{own.id}",
        json={"status": "PUBLISHED"},
        headers=headers,
    )
    assert allowed.status_code == 200
    assert allowed.json()["status"] == "PUBLISHED"

    denied = client.patch(
        f"/api/v1/courses/{other.id}",
        json={"status": "PUBLISHED"},
        headers=headers,
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"


def test_admin_can_patch_any_course() -> None:
    client, use_case = _setup_client()
    course = asyncio.run(
        use_case.create_course(
            title="Managed By Professor 20",
            description=None,
            professor_id=20,
            status="DRAFT",
        )
    )
    token = _make_token(sub="1", role="admin")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.patch(
        f"/api/v1/courses/{course.id}",
        json={"status": "PUBLISHED"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "PUBLISHED"


def test_student_sees_only_assigned_courses() -> None:
    client, use_case = _setup_client()
    c1 = asyncio.run(
        use_case.create_course(
            title="Assigned Student Course",
            description=None,
            professor_id=10,
            status="PUBLISHED",
        )
    )
    c2 = asyncio.run(
        use_case.create_course(
            title="Unassigned Student Course",
            description=None,
            professor_id=20,
            status="PUBLISHED",
        )
    )
    token = _make_token(sub="100", role="student", courses=[str(c1.id)])
    headers = {"Authorization": f"Bearer {token}"}

    listing = client.get("/api/v1/courses", headers=headers)
    assert listing.status_code == 200
    data = listing.json()["data"]
    assert len(data) == 1
    assert data[0]["id"] == str(c1.id)
    assert listing.json()["pagination"]["total"] == 1

    ok_detail = client.get(f"/api/v1/courses/{c1.id}", headers=headers)
    assert ok_detail.status_code == 200

    forbidden_detail = client.get(f"/api/v1/courses/{c2.id}", headers=headers)
    assert forbidden_detail.status_code == 403
    assert forbidden_detail.json()["error"]["code"] == "FORBIDDEN"


def test_create_course_idempotency_key_deduplicates() -> None:
    routers._idempotency_store.clear()
    client, _use_case = _setup_client()
    token = _make_token(sub="1", role="admin")
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": "11111111-1111-1111-1111-111111111111",
    }
    body = {
        "title": "Idempotent Course Title",
        "professor_id": 10,
        "status": "DRAFT",
    }

    first = client.post("/api/v1/courses", json=body, headers=headers)
    second = client.post("/api/v1/courses", json=body, headers=headers)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

    listing = client.get(
        "/api/v1/courses",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert listing.status_code == 200
    assert listing.json()["pagination"]["total"] == 1


def test_db_error_returns_500() -> None:
    class BrokenUseCase:
        async def list_courses(
            self,
            offset: int = 0,
            limit: int = 10,
            sort: str | None = None,
        ):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    settings = get_settings()
    app = create_app(settings=settings, routers=(courses_router,))
    app.dependency_overrides[get_course_use_case] = lambda: BrokenUseCase()
    client = TestClient(app, raise_server_exceptions=False)
    token = _make_token(sub="1", role="admin")

    response = client.get(
        "/api/v1/courses",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert response.headers.get("X-Request-ID")
