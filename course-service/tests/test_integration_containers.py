import asyncio
import shutil
import subprocess

import pytest

from src.core.config import get_settings
from src.infrastructure.redis_client import RedisAdapter

pytestmark = pytest.mark.integration


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return result.returncode == 0


@pytest.mark.skipif(not _docker_available(), reason="Docker daemon is not available")
def test_redis_adapter_with_testcontainers(monkeypatch) -> None:
    from testcontainers.core.config import testcontainers_config

    try:
        from testcontainers.community.redis import RedisContainer
    except ImportError:
        from testcontainers.redis import RedisContainer

    monkeypatch.setattr(testcontainers_config, "ryuk_disabled", True)

    async def run(redis_url: str) -> None:
        settings = get_settings()
        monkeypatch.setattr(settings.redis, "url", redis_url)
        adapter = RedisAdapter()
        await adapter.connect()
        try:
            await adapter.set("sample:key", "value", ttl=30)
            assert await adapter.get("sample:key") == "value"
            await adapter.delete("sample:key")
            assert await adapter.get("sample:key") is None

            allowed1, _ttl1 = await adapter.check_rate_limit("rl:test", 2, 10)
            allowed2, _ttl2 = await adapter.check_rate_limit("rl:test", 2, 10)
            allowed3, retry_after = await adapter.check_rate_limit("rl:test", 2, 10)
            assert allowed1 is True
            assert allowed2 is True
            assert allowed3 is False
            assert retry_after >= 1
        finally:
            await adapter.close()

    with RedisContainer("redis:7-alpine") as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)
        asyncio.run(run(f"redis://{host}:{port}/0"))
