import asyncio
import json
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from src.core.config import get_settings
from src.infrastructure.http.acl import ExternalServiceACL
from src.infrastructure.http.client import (
    CircuitBreakerOpenError,
    ExternalServiceError,
    ReliableHttpClient,
)
from src.web.app import create_app
from src.web.webhooks import (
    WebhookInbox,
    compute_webhook_signature,
    get_webhook_inbox,
    webhooks_router,
)

pytestmark = pytest.mark.integration


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def flaky_url() -> str:
    port = _get_free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "tests.flaky_server:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 5.0
    ready = False
    while time.monotonic() < deadline:
        try:
            with httpx.Client(trust_env=False) as probe:
                resp = probe.get(url, timeout=0.5)
            if resp.status_code == 200:
                ready = True
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    if not ready:
        proc.terminate()
        proc.wait(timeout=3)
        raise RuntimeError("flaky_server failed to start")
    try:
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def _make_webhook_client() -> TestClient:
    settings = get_settings()
    app = create_app(settings=settings, routers=(webhooks_router,))
    inbox = WebhookInbox()
    app.dependency_overrides[get_webhook_inbox] = lambda: inbox
    return TestClient(app)


def test_client_success(flaky_url: str) -> None:
    async def run() -> None:
        client = ReliableHttpClient(
            base_url=flaky_url,
            timeout_seconds=1.0,
            max_retries=1,
            retry_backoff_seconds=0.05,
        )
        status_code, _body = await client.get("/", params={"status_code": 200})
        assert status_code == 200

    asyncio.run(run())


def test_client_retries_on_500_and_opens_circuit_breaker(flaky_url: str) -> None:
    async def run() -> None:
        client = ReliableHttpClient(
            base_url=flaky_url,
            timeout_seconds=1.0,
            max_retries=1,
            retry_backoff_seconds=0.02,
            failure_threshold=2,
            recovery_timeout=30.0,
        )
        with pytest.raises(ExternalServiceError):
            await client.get("/", params={"status_code": 500})
        with pytest.raises(ExternalServiceError):
            await client.get("/", params={"status_code": 500})
        with pytest.raises(CircuitBreakerOpenError):
            await client.get("/", params={"status_code": 200})

    asyncio.run(run())


def test_client_timeout_on_delay(flaky_url: str) -> None:
    async def run() -> None:
        client = ReliableHttpClient(
            base_url=flaky_url,
            timeout_seconds=0.3,
            max_retries=0,
            retry_backoff_seconds=0.02,
        )
        with pytest.raises(ExternalServiceError):
            await client.get("/", params={"delay": 2})

    asyncio.run(run())


def test_client_broken_content(flaky_url: str) -> None:
    async def run() -> None:
        client = ReliableHttpClient(
            base_url=flaky_url,
            timeout_seconds=1.0,
            max_retries=0,
            retry_backoff_seconds=0.02,
        )
        with pytest.raises(ExternalServiceError):
            await client.get("/", params={"broken_content": "true"})

    asyncio.run(run())


def test_client_broken_stream(flaky_url: str) -> None:
    async def run() -> None:
        client = ReliableHttpClient(
            base_url=flaky_url,
            timeout_seconds=1.0,
            max_retries=0,
            retry_backoff_seconds=0.02,
        )
        with pytest.raises(ExternalServiceError):
            await client.get("/", params={"broken_stream": "true", "delay": 0})

    asyncio.run(run())


def test_acl_translates_errors_to_false(flaky_url: str) -> None:
    async def run() -> None:
        healthy_client = ReliableHttpClient(
            base_url=flaky_url,
            timeout_seconds=1.0,
            max_retries=0,
            retry_backoff_seconds=0.02,
        )
        healthy_acl = ExternalServiceACL(client=healthy_client)
        assert await healthy_acl.check_external_health() is True

        dead_client = ReliableHttpClient(
            base_url="http://127.0.0.1:1",
            timeout_seconds=0.2,
            max_retries=0,
            retry_backoff_seconds=0.02,
        )
        dead_acl = ExternalServiceACL(client=dead_client)
        assert await dead_acl.check_external_health() is False

    asyncio.run(run())


def test_bulkhead_limits_concurrency() -> None:
    active = 0
    max_active = 0

    class SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal active, max_active
            active += 1
            if active > max_active:
                max_active = active
            await asyncio.sleep(0.05)
            active -= 1
            return httpx.Response(status_code=200, content=b"ok")

    async def run() -> None:
        client = ReliableHttpClient(
            base_url="http://example.local",
            timeout_seconds=1.0,
            max_retries=0,
            retry_backoff_seconds=0.01,
            max_concurrency=2,
            transport=SlowTransport(),
        )
        results = await asyncio.gather(
            client.get("/"),
            client.get("/"),
            client.get("/"),
            client.get("/"),
        )
        assert len(results) == 4
        assert max_active <= 2

    asyncio.run(run())


def test_webhook_valid_and_duplicate() -> None:
    client = _make_webhook_client()
    settings = get_settings()
    event_id = str(uuid4())
    raw_body = json.dumps(
        {
            "event_id": event_id,
            "event_type": "user.updated",
            "data": {"user_id": 42},
        }
    ).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = compute_webhook_signature(
        secret=settings.webhook.secret,
        timestamp=timestamp,
        raw_body=raw_body,
    )
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": timestamp,
        "X-Webhook-Signature": signature,
    }

    first = client.post("/api/v1/webhooks/events", content=raw_body, headers=headers)
    assert first.status_code == 202
    assert first.json() == {"status": "accepted", "event_id": event_id}

    second = client.post("/api/v1/webhooks/events", content=raw_body, headers=headers)
    assert second.status_code == 200
    assert second.json() == {"status": "duplicate", "event_id": event_id}


def test_webhook_invalid_signature_rejected() -> None:
    client = _make_webhook_client()
    raw_body = json.dumps(
        {
            "event_id": str(uuid4()),
            "event_type": "user.updated",
            "data": {},
        }
    ).encode("utf-8")
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": timestamp,
        "X-Webhook-Signature": "wrong-signature",
    }
    resp = client.post("/api/v1/webhooks/events", content=raw_body, headers=headers)
    assert resp.status_code == 401


def test_webhook_expired_timestamp_rejected() -> None:
    client = _make_webhook_client()
    settings = get_settings()
    raw_body = json.dumps(
        {
            "event_id": str(uuid4()),
            "event_type": "user.updated",
            "data": {},
        }
    ).encode("utf-8")
    old_timestamp = str(int(time.time()) - settings.webhook.max_age_seconds - 60)
    signature = compute_webhook_signature(
        secret=settings.webhook.secret,
        timestamp=old_timestamp,
        raw_body=raw_body,
    )
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": old_timestamp,
        "X-Webhook-Signature": signature,
    }
    resp = client.post("/api/v1/webhooks/events", content=raw_body, headers=headers)
    assert resp.status_code == 400
