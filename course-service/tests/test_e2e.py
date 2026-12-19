import os

import httpx
import pytest


@pytest.mark.e2e
def test_e2e_running_service() -> None:
    base_url = os.getenv("E2E_BASE_URL", "http://127.0.0.1:8000")
    with httpx.Client(trust_env=False, timeout=2.0) as client:
        try:
            health = client.get(f"{base_url}/service/")
        except httpx.HTTPError:
            pytest.skip(f"E2E service is not running at {base_url}")

        assert health.status_code == 200
        assert health.json() == {"healthy": True}
        assert health.headers.get("X-Request-ID")

        docs = client.get(f"{base_url}/docs")
        assert docs.status_code == 200

        openapi = client.get(f"{base_url}/openapi.json")
        assert openapi.status_code == 200

        unauthorized = client.get(f"{base_url}/api/v1/courses")
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["code"] == "TOKEN_MISSING"
