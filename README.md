# course-services

Платформа управления учебными курсами.

## Сервисы

- `course-service` — управление курсами
- `bff`, `code-coordinator`, `plagiarism-service` — запланированы

## Запуск и тесты (`course-service`)

```bash
cd course-service
uv sync
uv run uvicorn src.main:app --host 127.0.0.1 --port 8888 --env-file ".env" --workers 1 --log-level info --no-access-log --log-config log-config.yaml
uv run pytest
```

## ЛР № 2: API `course-service`

- **Роли**: Администратор (CRUD курсов, запись студентов), Преподаватель (просмотр, `PATCH` своих курсов, список студентов), Студент (просмотр курсов).
- **Правила**: JWT (`Bearer`), `Idempotency-Key` (UUID) на `POST`, пагинация `offset`/`limit` и сортировка `sort`.
- **Ошибки (`application/problem+json`)**: `{error: {code, message, status, path, request_id}}` (`TOKEN_MISSING`, `TOKEN_INVALID`, `TOKEN_EXPIRED`, `COURSE_NOT_FOUND`).

| Метод | Адрес | Актор | Коды |
|-------|-------|-------|------|
| `POST` | `/api/v1/courses` | Администратор | 201, 401, 403 |
| `GET` | `/api/v1/courses` | Преподаватель, студент | 200, 401 |
| `GET` | `/api/v1/courses/{course_id}` | Преподаватель, студент | 200, 401, 403, 404 |
| `PATCH` | `/api/v1/courses/{course_id}` | Преподаватель | 200, 401, 403, 404 |
| `PUT` | `/api/v1/courses/{course_id}` | Администратор | 200, 401, 403, 404 |
| `DELETE` | `/api/v1/courses/{course_id}` | Администратор | 204, 401, 403, 404 |
| `GET` | `/api/v1/courses/{course_id}/students` | Преподаватель, админ | 200, 401, 403, 404 |
| `POST` | `/api/v1/courses/{course_id}/students/{student_id}` | Администратор | 201, 401, 403, 404 |
| `DELETE` | `/api/v1/courses/{course_id}/students/{student_id}` | Администратор | 204, 401, 403, 404 |

Контракт: [`course-service/openapi.yaml`](course-service/openapi.yaml). Генерация:
```bash
cd course-service
uv add --dev fastapi-code-generator
uv run fastapi-codegen --input openapi.yaml --output generated --output-model-type pydantic_v2.BaseModel
```

## ЛР № 4: Архитектура и паттерны (ADR)

### Сравнение архитектурных паттернов

| Паттерн | Плюсы | Минусы | Применимость |
|---------|-------|--------|--------------|
| MVC | Простой старт | Размывает бизнес-логику в контроллерах/моделях | Для UI-приложений, не лучший для API |
| MVP | Чёткая логика в Presenter | Избыточный View-слой для REST API | Для desktop/mobile UI |
| MVVM | Удобный data binding | Не нужен без реактивного UI | Для frontend/mobile |
| Layered Architecture | Простое разделение по слоям | Риск жёсткой связности с БД | Подходит как основа |
| Hexagonal Architecture (Ports & Adapters) | Изоляция домена, простая замена БД/клиентов и тесты | Чуть больше интерфейсов | Хорошо подходит для микросервиса |
| Clean Architecture | Строгие границы зависимостей | Избыточная вложенность для небольшого сервиса | Оверхед на текущем масштабе |

**Решение:** выбран гибрид **Layered + Hexagonal Architecture (Ports & Adapters)**.

### Слои `course-service/src`

- `src/domain/` — сущности (`CourseEntity`, `OutboxEvent`), доменные ошибки (`CourseNotFoundError`) и порты (`CourseRepository`, `OutboxRepository` через `abc.ABC`, `UnitOfWork` через `typing.Protocol`).
- `src/core/` — use cases (`CourseUseCase`), конфиг и зависимости (`get_course_use_case`, JWT/RBAC). Не зависит от FastAPI-роутов и способа хранения.
- `src/infrastructure/` — адаптеры хранения (`InMemoryCourseRepository`, `InMemoryOutboxRepository`, `InMemoryUnitOfWork` с откатом снимка состояния).
- `src/web/` — HTTP-слой (FastAPI роуты, Pydantic-схемы, middleware и обработчики ошибок, в том числе `CourseNotFoundError -> 404`).

### Паттерны и принципы

- **Repository / Adapter** — абстракция доступа к курсам и outbox-событиям, легко заменить на SQLAlchemy в ЛР № 5.
- **Unit of Work** — общая граница транзакции для изменений курса и записи событий с автоматическим rollback при ошибке.
- **Transactional Outbox** — события `course.created`, `course.updated`, `course.replaced`, `course.deleted` сохраняются в той же транзакции, что и сущность.
- **Factory Method** — `create_app(...)` и фабрики зависимостей (`require_roles(...)`, `get_course_use_case()`).
- **Chain of Responsibility** — middleware (`request_id_middleware`) и обработчики исключений FastAPI.
- **Принципы:** SOLID (DIP через порты, SRP по слоям), DRY, KISS, YAGNI, GRASP (Information Expert, Low Coupling, Indirection).

## ЛР № 5: ORM, миграции и N+1

- **ER-диаграмма**: [`course-service/docs/er-diagram.svg`](course-service/docs/er-diagram.svg) — `courses` ↔ `course_settings` (1:1), `courses` → `modules` (1:N), `courses` ↔ `students` через `course_students` (N:M), `outbox_events` (отдельная таблица событий без FK).
- **ORM-модели**: `course-service/src/infrastructure/db/models.py` (`AsyncAttrs` + `DeclarativeBase`).
- **Асинхронный доступ**: `SqlAlchemyCourseRepository`, `SqlAlchemyOutboxRepository`, `SqlAlchemyUnitOfWork` (заменяет `InMemoryUnitOfWork` в `get_course_use_case()`).
- **Конкурентные изменения**: оптимистичная блокировка через `version_id_col = version`; `StaleDataError` конвертируется в `ConflictError` → `HTTP 409`.
- **N+1**: в `tests/test_db_repository.py` через `sqlalchemy.event` (`before_cursor_execute`) и `sqlalchemy.inspect` подтверждено 4 `SELECT` при ленивой загрузке модулей для 3 курсов (`1 + 3`) и 2 `SELECT` при `selectinload(CourseModel.modules)` в `list_with_modules()`.
- **Настройки**: `DatabaseSettings` (`DB__URL`, `DB__ECHO`), логгер `sqlalchemy.engine` в `course-service/log-config.yaml`.

Миграции (`course-service`):
```bash
uv run alembic revision --autogenerate -m "init_schema"
uv run alembic upgrade head
uv run alembic downgrade base
uv run alembic upgrade head
```

## ЛР № 6: Интеграции, отказоустойчивость и Webhook

### Внешние сервисы и политики

| Сервис | Назначение | Timeout | Retry | Circuit Breaker | Bulkhead |
|--------|------------|---------|-------|-----------------|----------|
| `user-service` | Проверка преподавателей и студентов | `INTEGRATION__TIMEOUT_SECONDS` (2.0 с) | `INTEGRATION__MAX_RETRIES` (2) + линейный backoff | Порог 3 ошибки, восстановление 10 с | `INTEGRATION__MAX_CONCURRENCY` (5) |
| `notification-service` | Уведомления о событиях курса | `INTEGRATION__TIMEOUT_SECONDS` (2.0 с) | `INTEGRATION__MAX_RETRIES` (2) + линейный backoff | Порог 3 ошибки, восстановление 10 с | `INTEGRATION__MAX_CONCURRENCY` (5) |
| `plagiarism-service` | Проверка работ курса | `INTEGRATION__TIMEOUT_SECONDS` (2.0 с) | `INTEGRATION__MAX_RETRIES` (2) + линейный backoff | Порог 3 ошибки, восстановление 10 с | `INTEGRATION__MAX_CONCURRENCY` (5) |

- **HTTP-клиент и ACL**: `course-service/src/infrastructure/http/client.py` (`ReliableHttpClient`, `SimpleCircuitBreaker` на `httpx`), `course-service/src/infrastructure/http/acl.py` (`ExternalServiceACL`), порт `ExternalIntegrationPort` в `src/domain/ports.py`.
- **Webhook**: `POST /api/v1/webhooks/events` (`course-service/src/web/webhooks.py`):
  - подпись `X-Webhook-Signature` = `HMAC-SHA256(secret, "{timestamp}." + raw_body)` через `hmac.compare_digest` (защита от подмен);
  - проверка свежести `X-Webhook-Timestamp` в пределах `WEBHOOK__MAX_AGE_SECONDS` (защита от replay-атак);
  - дедупликация по `event_id` (`202 accepted` при первом получении, `200 duplicate` при повторе).
- **Переменные окружения**: `INTEGRATION__BASE_URL`, `INTEGRATION__TIMEOUT_SECONDS`, `INTEGRATION__MAX_RETRIES`, `INTEGRATION__RETRY_BACKOFF_SECONDS`, `INTEGRATION__MAX_CONCURRENCY`, `INTEGRATION__CIRCUIT_FAILURE_THRESHOLD`, `INTEGRATION__CIRCUIT_RECOVERY_TIMEOUT`, `WEBHOOK__SECRET`, `WEBHOOK__MAX_AGE_SECONDS`.
- **Тесты отказов**: `course-service/tests/flaky_server.py` и `course-service/tests/test_integrations.py` (`500`, `delay`/timeout, `broken_content`, `broken_stream`, Circuit Breaker, Bulkhead, ACL, Webhook).
