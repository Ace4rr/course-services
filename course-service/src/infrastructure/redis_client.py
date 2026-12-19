import logging
import redis.asyncio as aioredis
from redis.exceptions import RedisError
from src.core.config import get_settings


logger = logging.getLogger(__name__)
_RATE_LIMIT_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call("TTL", KEYS[1])
return {current, ttl}
"""


class RedisAdapter:
    def __init__(self) -> None:
        self._client: aioredis.Redis | None = None

    async def connect(self) -> None:
        settings = get_settings()
        self._client = aioredis.from_url(
            settings.redis.url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        try:
            await self._client.ping()
            logger.info("Connected to Redis")
        except RedisError as exc:
            logger.warning("Redis unavailable at startup: %s", exc)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def get(self, key: str) -> str | None:
        if self._client is None:
            return None
        try:
            value: str | None = await self._client.get(key)
            return value
        except RedisError as exc:
            logger.warning("Redis GET failed for key=%s: %s", key, exc)
            return None

    async def set(self, key: str, value: str, ttl: int) -> None:
        if self._client is None:
            return
        try:
            await self._client.set(key, value, ex=ttl)
        except RedisError as exc:
            logger.warning("Redis SET failed for key=%s: %s", key, exc)

    async def delete(self, *keys: str) -> None:
        if self._client is None or not keys:
            return
        try:
            await self._client.delete(*keys)
        except RedisError as exc:
            logger.warning("Redis DELETE failed for keys=%s: %s", keys, exc)

    async def incr(self, key: str) -> int | None:
        if self._client is None:
            return None
        try:
            result: int = await self._client.incr(key)
            return result
        except RedisError as exc:
            logger.warning("Redis INCR failed for key=%s: %s", key, exc)
            return None

    async def check_rate_limit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        if self._client is None:
            return True, 0
        try:
            result = await self._client.eval(
                _RATE_LIMIT_LUA,
                1,
                key,
                str(window_seconds),
            )
            current_count = int(result[0])
            ttl = max(int(result[1]), 1)
            return current_count <= limit, ttl
        except RedisError as exc:
            logger.warning("Redis rate limit failed for key=%s: %s", key, exc)
            return True, 0

redis_adapter = RedisAdapter()
