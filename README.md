# course-services

Сервис управления учебными курсами (`course-service`).

## Запуск и тесты

```bash
cd course-service
uv sync
uv run alembic upgrade head
uv run uvicorn src.main:app --host 127.0.0.1 --port 8888 --env-file ".env" --log-config log-config.yaml
uv run pytest
```

## Контракт API (ЛР № 2–3)

- Спецификация: [`course-service/openapi.yaml`](course-service/openapi.yaml).
- Маршруты: `/api/v1/courses` (`GET`, `POST`), `/api/v1/courses/{course_id}` (`GET`, `PATCH`, `PUT`, `DELETE`).
- Безопасность и контракт: JWT (`Bearer`), RBAC (`admin`, `professor`, `student`), заголовок `Idempotency-Key` (UUID) на `POST`, пагинация `offset`/`limit`, сортировка `sort`.
- Формат ошибок: `application/problem+json` (`code`, `message`, `status_code`, `path`, `request_id`).

## Архитектура / ADR (ЛР № 4)

- Выбор: **Layered + Hexagonal Architecture (Ports & Adapters)**. `MVC`/`MVP`/`MVVM` избыточны для REST API без UI; `Clean Architecture` избыточна по вложенности для сервиса текущего объёма.
- Слои (`course-service/src`): `domain/` (сущности, ошибки, порты `abc.ABC` и `typing.Protocol`), `core/` (`CourseUseCase`, конфиг, DI), `infrastructure/` (адаптеры хранения и HTTP), `web/` (FastAPI-роуты, схемы, middleware).
- Паттерны: `Repository`, `Unit of Work`, `Transactional Outbox`, `Factory Method`, `Chain of Responsibility`.
- Принципы: `SOLID`, `DRY`, `KISS`, `YAGNI`, `GRASP`.

## Хранение данных и миграции (ЛР № 5)

- ER-диаграмма: [`course-service/docs/er-diagram.svg`](course-service/docs/er-diagram.svg).
- ORM: async SQLAlchemy 2 (`AsyncAttrs`, `DeclarativeBase`), оптимистичная блокировка (`version_id_col`, `StaleDataError -> ConflictError -> HTTP 409`).
- N+1: устраняется через `selectinload(CourseModel.modules)` в `SqlAlchemyCourseRepository.list_with_modules()`; проверка через `sqlalchemy.event` и `inspect` в `tests/test_db_repository.py`.
- Конфигурация: `DB__URL`, `DB__ECHO`; логгер `sqlalchemy.engine` в `course-service/log-config.yaml`.
- Миграции: `uv run alembic revision --autogenerate -m "init_schema"`, `uv run alembic upgrade head`, `uv run alembic downgrade base`.

## Внешние интеграции и Webhook (ЛР № 6)

- Внешние сервисы: `user-service`, `notification-service`, `plagiarism-service`.
- Политики отказоустойчивости (`ReliableHttpClient` на `httpx`): `Timeout`, `Retry` с линейным backoff, `Circuit Breaker`, `Bulkhead` (`asyncio.Semaphore`).
- ACL: `ExternalServiceACL`, порт `ExternalIntegrationPort`.
- Webhook: `POST /api/v1/webhooks/events` — проверка `X-Webhook-Signature` (`HMAC-SHA256`, `hmac.compare_digest`), свежесть `X-Webhook-Timestamp`, дедупликация по `event_id` (`202 accepted` / `200 duplicate`).
- Конфигурация: `INTEGRATION__BASE_URL`, `INTEGRATION__TIMEOUT_SECONDS`, `INTEGRATION__MAX_RETRIES`, `INTEGRATION__RETRY_BACKOFF_SECONDS`, `INTEGRATION__MAX_CONCURRENCY`, `INTEGRATION__CIRCUIT_FAILURE_THRESHOLD`, `INTEGRATION__CIRCUIT_RECOVERY_TIMEOUT`, `WEBHOOK__SECRET`, `WEBHOOK__MAX_AGE_SECONDS`.
