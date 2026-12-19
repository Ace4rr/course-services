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

## Кеширование и фоновые задачи (ЛР № 7)

- Кэш (`Cache Aside`, `RedisAdapter` в `course-service/src/infrastructure/redis_client.py`): карточка курса `course:{id}` (`REDIS__COURSE_CACHE_TTL`, 300 с), списки `courses:v{version}:{offset}:{limit}:{sort}` (`REDIS__LIST_CACHE_TTL`, 60 с).
- Инвалидация: при создании, обновлении, замене и удалении курса удаляется ключ карточки и увеличивается счётчик `courses:list_version`.
- Rate limiting: `rate_limit_middleware` (Lua-скрипт `INCR`/`EXPIRE`/`TTL`), `REDIS__RATE_LIMIT_REQUESTS` (60), `REDIS__RATE_LIMIT_WINDOW` (60 с), ответ `429` с `Retry-After`.
- Фоновые задачи (`Celery`, `src/infrastructure/celery_app.py`, `src/tasks/course_tasks.py`): `dispatch_submission_check` (retry + exponential backoff, идемпотентность через `SET NX EX`), `send_course_notification` (`autoretry_for`, `retry_backoff`, `retry_jitter`), периодические `process_outbox_events` и `cleanup_stale_submissions` (`beat_schedule`).
- Конфигурация: `REDIS__URL`, `REDIS__CACHE_ENABLED`, `REDIS__IDEMPOTENCY_TTL`, `CELERY__BROKER_URL`, `CELERY__RESULT_BACKEND`, `CELERY__TASK_ALWAYS_EAGER`.

## Контейнеризация, тесты и CI (ЛР № 8)

- Docker: многоэтапный `course-service/Dockerfile` (сборка через `uv`, копирование `alembic.ini` и `migrations/`, запуск от непривилегированного `appuser`), исключения в `course-service/.dockerignore`.
- Оркестрация: `docker-compose.yml` (`db`, `redis`, `celery-worker`, `course-service` в общей сети `backend`; наружу открыт только порт `8000` у `course-service`). Пример env: `course-service/.env.example`.
- Тестирование: `uv run pytest --cov=src --cov-fail-under=75` (покрытие >= 75 %); интеграционный тест с `testcontainers` в `course-service/tests/test_integration_containers.py` (запускается при доступном Docker).
- CI: `.github/workflows/ci.yml` (`ruff check --select E,F,W`, `pytest --cov=src --cov-fail-under=75`, сборка образа `course-service/ace4rr:20261219`).
