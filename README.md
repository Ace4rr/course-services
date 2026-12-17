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
