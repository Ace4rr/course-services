import hashlib
import hmac
import time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse

from src.core.config import get_settings
from src.web.middlewares import AppError
from src.web.schemas import BaseSchemaModel


class WebhookPayload(BaseSchemaModel):
    event_id: UUID
    event_type: str
    data: dict[str, Any]


class WebhookResponse(BaseSchemaModel):
    status: str
    event_id: UUID


class WebhookInbox:
    def __init__(self) -> None:
        self._processed_ids: set[UUID] = set()
        self._events: list[WebhookPayload] = []

    def is_duplicate(self, event_id: UUID) -> bool:
        return event_id in self._processed_ids

    def save(self, payload: WebhookPayload) -> None:
        self._processed_ids.add(payload.event_id)
        self._events.append(payload)


_webhook_inbox = WebhookInbox()


def get_webhook_inbox() -> WebhookInbox:
    return _webhook_inbox


def compute_webhook_signature(
    secret: str,
    timestamp: str,
    raw_body: bytes,
) -> str:
    signed_content = f"{timestamp}.".encode("utf-8") + raw_body
    return hmac.new(
        secret.encode("utf-8"),
        signed_content,
        hashlib.sha256,
    ).hexdigest()


webhooks_router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


@webhooks_router.post("/events", response_model=WebhookResponse)
async def receive_webhook_event(
    request: Request,
    payload: WebhookPayload,
    x_webhook_timestamp: str | None = Header(default=None, alias="X-Webhook-Timestamp"),
    x_webhook_signature: str | None = Header(default=None, alias="X-Webhook-Signature"),
    inbox: WebhookInbox = Depends(get_webhook_inbox),
) -> JSONResponse:
    settings = get_settings()
    raw_body = await request.body()
    signature = x_webhook_signature
    timestamp = x_webhook_timestamp

    if timestamp is None:
        raise AppError(
            code="WEBHOOK_EXPIRED",
            message="Устаревшая метка времени вебхука",
            status_code=400,
        )
    try:
        timestamp_int = int(timestamp)
    except ValueError as exc:
        raise AppError(
            code="WEBHOOK_EXPIRED",
            message="Устаревшая метка времени вебхука",
            status_code=400,
        ) from exc

    if abs(time.time() - timestamp_int) > settings.webhook.max_age_seconds:
        raise AppError(
            code="WEBHOOK_EXPIRED",
            message="Устаревшая метка времени вебхука",
            status_code=400,
        )

    expected = compute_webhook_signature(
        secret=settings.webhook.secret,
        timestamp=timestamp,
        raw_body=raw_body,
    )
    if signature is None or not hmac.compare_digest(expected, signature):
        raise AppError(
            code="INVALID_SIGNATURE",
            message="Неверная подпись вебхука",
            status_code=401,
        )

    payload = WebhookPayload.model_validate_json(raw_body)
    if inbox.is_duplicate(payload.event_id):
        return JSONResponse(
            status_code=200,
            content={
                "status": "duplicate",
                "event_id": str(payload.event_id),
            },
        )

    inbox.save(payload)
    return JSONResponse(
        status_code=202,
        content={
            "status": "accepted",
            "event_id": str(payload.event_id),
        },
    )
