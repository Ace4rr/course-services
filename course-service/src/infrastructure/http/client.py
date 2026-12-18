import asyncio
import time
from typing import Any

import httpx


class ExternalServiceError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class CircuitBreakerOpenError(ExternalServiceError):
    pass


class SimpleCircuitBreaker:
    def __init__(self, failure_threshold: int, recovery_timeout: float) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.state = "CLOSED"
        self.opened_at: float | None = None

    def allow_request(self) -> bool:
        if self.state == "CLOSED":
            return True
        if self.state == "OPEN":
            if (
                self.opened_at is not None
                and time.monotonic() - self.opened_at >= self.recovery_timeout
            ):
                self.state = "HALF_OPEN"
                return True
            return False
        return True

    def record_success(self) -> None:
        self.failure_count = 0
        self.state = "CLOSED"
        self.opened_at = None

    def record_failure(self) -> None:
        self.failure_count += 1
        if self.state == "HALF_OPEN" or self.failure_count >= self.failure_threshold:
            self.state = "OPEN"
            self.opened_at = time.monotonic()


class ReliableHttpClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 2.0,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.2,
        max_concurrency: int = 5,
        failure_threshold: int = 3,
        recovery_timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
        trust_env: bool = False,
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds
        self.max_concurrency = max_concurrency
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.trust_env = trust_env
        self._transport = transport
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._circuit_breaker = SimpleCircuitBreaker(
            failure_threshold=failure_threshold,
            recovery_timeout=recovery_timeout,
        )

    async def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[int, bytes]:
        if not self._circuit_breaker.allow_request():
            raise CircuitBreakerOpenError(message="Circuit breaker is open")

        async with self._semaphore:
            last_error: Exception | None = None
            last_status: int | None = None

            for attempt in range(self.max_retries + 1):
                timeout = httpx.Timeout(self.timeout_seconds)
                try:
                    async with httpx.AsyncClient(
                        base_url=self.base_url,
                        timeout=timeout,
                        transport=self._transport,
                        trust_env=self.trust_env,
                    ) as client:
                        response = await client.get(path, params=params)
                        if response.status_code >= 500:
                            last_status = response.status_code
                            last_error = None
                        else:
                            self._circuit_breaker.record_success()
                            return response.status_code, response.content
                except (
                    httpx.TimeoutException,
                    httpx.TransportError,
                    httpx.RemoteProtocolError,
                    httpx.DecodingError,
                ) as exc:
                    last_error = exc
                    last_status = None

                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_backoff_seconds * (attempt + 1))

            self._circuit_breaker.record_failure()
            if last_status is not None:
                raise ExternalServiceError(
                    message=f"External service returned {last_status}",
                    status_code=last_status,
                )
            raise ExternalServiceError(
                message=f"External service request failed: {last_error}",
                status_code=None,
            )
