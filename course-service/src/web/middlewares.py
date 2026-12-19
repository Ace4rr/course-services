from src.core.config import get_settings
from src.infrastructure.redis_client import redis_adapter


async def rate_limit_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    if request.url.path.startswith(("/service", "/docs", "/openapi.json")):
        return await call_next(request)

    settings = get_settings()
    client_host = request.client.host if request.client else "unknown"
    key = f"ratelimit:{client_host}:{request.url.path}"

    allowed, retry_after = await redis_adapter.check_rate_limit(
        key=key,
        limit=settings.redis.rate_limit_requests,
        window_seconds=settings.redis.rate_limit_window,
    )
    if not allowed:
        response = _build_error_response(
            request=request,
            code="RATE_LIMIT_EXCEEDED",
            message="Превышен лимит запросов",
            status_code=429,
        )
        response.headers["Retry-After"] = str(retry_after)
        return response

    return await call_next(request)