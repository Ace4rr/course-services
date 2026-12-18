from src.domain.ports import ExternalIntegrationPort
from src.infrastructure.http.client import ExternalServiceError, ReliableHttpClient


class ExternalServiceACL(ExternalIntegrationPort):
    def __init__(self, client: ReliableHttpClient) -> None:
        self._client = client

    async def check_external_health(self) -> bool:
        try:
            status_code, _body = await self._client.get("/")
        except ExternalServiceError:
            return False
        return 200 <= status_code < 300
