<div align="center">

# InTouch

Веб-мессенджер с личными и групповыми чатами, обменом файлами и серверным шифрованием сообщений и вложений.

<a href="https://intouch.plokhart.xyz">
  <img src="https://img.shields.io/badge/Открыть_мессенджер-intouch.plokhart.xyz-2563eb?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Открыть мессенджер" />
</a>

<br/><br/>

[![CI](https://github.com/Denisplokhikh/messenger/actions/workflows/ci.yml/badge.svg)](https://github.com/Denisplokhikh/messenger/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

</div>

---

## Возможности

- Личные и групповые чаты, поиск собеседников по имени.
- Ответы на сообщения, редактирование и удаление своих сообщений.
- Обмен файлами до 50 МБ и предварительный просмотр изображений.
- Онлайн-статус и индикатор набора сообщения.
- Подгрузка истории переписки при прокрутке.
- Настройка профиля, обрезка аватара и смена пароля.
- Адаптивный интерфейс для компьютеров и смартфонов.

## Архитектура

В продакшене прокси Coolify направляет запросы по домену в контейнер `frontend`. Внутри него Nginx отдаёт файлы React-приложения и проксирует `/api/` (включая WebSocket) и `/media/` на `backend:8000`.

```mermaid
flowchart TD
    Client[React Web Client] <-->|HTTPS / WSS| Proxy[Coolify Reverse Proxy]

    subgraph Docker[Docker Compose]
        Nginx[Nginx · Static Files / Reverse Proxy]
        subgraph Backend[FastAPI · Uvicorn]
            W1[Worker 1]
            W2[Worker 2]
        end
        Nginx <-->|REST / WebSocket| Backend
        W1 <--> Redis[(Redis Pub/Sub)]
        W2 <--> Redis
        Backend <--> DB[(PostgreSQL)]
    end

    Proxy <-->|HTTP / WS| Nginx
    Backend <-->|S3 API| S3[Yandex Object Storage]
```

### Доставка событий

Каждый воркер Uvicorn видит только свои WebSocket-соединения. Например, первый воркер [сохраняет сообщение](backend/app/services/message_service.py) в PostgreSQL и публикует событие в [Redis Pub/Sub](backend/app/services/event_bus.py). Если получатель подключён ко второму воркеру, тот получает событие и отправляет сообщение по WebSocket.

При недоступности Redis рассылка ограничена текущим воркером. Подписка восстанавливается автоматически, но пропущенные события Redis не воспроизводит. История переписки хранится в PostgreSQL и загружается с помощью курсорной пагинации.

### Обработка вложений

Сервер создаёт миниатюры изображений и [шифрует вложения](backend/app/services/attachment_storage.py) блоками по 64 КБ с помощью AES-256-GCM перед загрузкой в приватный бакет S3. При скачивании сервер проверяет временную подписанную ссылку и расшифровывает файл по мере передачи клиенту.

[Фоновая задача](backend/app/services/attachment_cleanup.py) удаляет вложения, которые не были отправлены. Блокировка PostgreSQL (advisory lock) не позволяет нескольким воркерам выполнять очистку одновременно.

### Безопасность

Для аутентификации используются JWT, для хеширования паролей — bcrypt. Текст сообщений шифруется на сервере с помощью Fernet перед записью в PostgreSQL. Это не сквозное шифрование: сервер имеет доступ к ключам.

## Стек

| Часть | Технологии |
|---|---|
| Backend | Python 3.13, FastAPI, SQLAlchemy 2.0 (asyncpg), Alembic, Pydantic, WebSockets, PyJWT, bcrypt, slowapi |
| Данные и хранение файлов | PostgreSQL 16, Yandex Object Storage (S3), boto3 |
| Обмен событиями | WebSocket, Redis Pub/Sub |
| Обработка файлов | Pillow, cryptography |
| Frontend | React 18, React Router, Zustand, Tailwind CSS v4, Vite |
| Тесты и CI | pytest, pytest-asyncio, GitHub Actions |
| Инфраструктура | Docker, Docker Compose, Nginx, Coolify, uv |

## Проверки в CI

При открытии и обновлении pull request, а также при пуше в `master` [GitHub Actions](.github/workflows/ci.yml) запускает PostgreSQL и Redis, применяет миграции Alembic и выполняет тесты backend. Отдельная проверка подтверждает, что подписчик получил событие через Redis Pub/Sub: одной локальной рассылки для её прохождения недостаточно.

Параллельно CI запускает линтер и сборку фронтенда, а также собирает Docker-образы обоих сервисов.

---

## Быстрый старт

### 1. Зависимости (uv)
Зависимости описаны в `pyproject.toml`, точные версии зафиксированы в `uv.lock`. Нужен [uv](https://docs.astral.sh/uv/):

```bash
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# Linux / macOS
curl -LsSf https://astral.sh/uv/install.sh | sh
```

```bash
uv sync                     # создаёт .venv и ставит всё, включая dev-группу (pytest, httpx)
uv run pytest -v            # тесты (нужен запущенный Postgres, см. ниже)
uv add <пакет>              # новая зависимость → обновит pyproject.toml и uv.lock
uv add --dev <пакет>        # dev-зависимость
```

После ручной правки `pyproject.toml` выполните `uv lock` и закоммитьте `uv.lock` — CI ставит зависимости с `--frozen` и упадёт, если lock-файл устарел.

### 2. Запуск через Docker (dev)

```bash
cp .env.example .env        # заполните ключи шифрования и настройки S3
docker compose up -d --build
```

- Приложение в Docker Compose доступно по адресу **http://127.0.0.1:3000**.
- Swagger UI: **http://127.0.0.1:8000/docs**, ReDoc: **http://127.0.0.1:8000/redoc**
- Adminer: **http://127.0.0.1:8080** (сервер `db`)
- Postgres: `127.0.0.1:5432`, креды из `.env`

Все порты слушают только `127.0.0.1`.

### Хранилище файлов

Укажите в `.env` или Coolify `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`. По умолчанию используется Yandex Object Storage (`https://storage.yandexcloud.net`, регион `ru-central1`). Бакет приватный, сервисному аккаунту нужны чтение, запись и удаление объектов. Для получения 404 вместо 403 при отсутствии объекта проверьте право на просмотр списка объектов бакета.

Все экземпляры backend должны использовать один бакет и одинаковые `SECRET_KEY`, `MESSAGE_ENCRYPTION_KEY`, `ATTACHMENT_ENCRYPTION_KEY`. Храните резервные копии ключей отдельно. Вложения и миниатюры шифруются до загрузки в `attachments/`, для обработки нужно место во временной директории. Аватарки в `avatars/` доступны публично через `/media/avatars/` на backend. Файлы, оставшиеся только на локальном диске, не читаются и не переносятся автоматически. Тесты подменяют S3 в памяти.

### 3. Продакшн (Coolify) и CI/CD

Прод описан в `docker-compose.prod.yml`: `db`, `redis`, `backend`, `frontend`. Порты наружу не открыты, HTTPS и WebSocket проксирует Coolify.

Контейнер backend применяет миграции один раз до запуска Uvicorn. По умолчанию работают два воркера. Чтобы вернуться к одному, задайте `WEB_CONCURRENCY=1` в Coolify и повторите деплой. Redis Pub/Sub передаёт события между воркерами. Каждый воркер видит только свои подключения, поэтому онлайн-статус при нескольких вкладках может быть неточным. При недоступности Redis локальная рассылка доходит только до клиентов текущего воркера.

Настройка ресурса в Coolify:
1. New Resource → репозиторий → Build Pack **Docker Compose**, файл `/docker-compose.prod.yml`.
2. Назначьте домен `https://chat.example.com:80` только сервису `frontend`. Удалите этот домен у `backend`. Nginx отдаёт интерфейс и проксирует `/api/` (включая WebSocket) и `/media/` на `backend:8000`.
3. Environment Variables: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `SECRET_KEY`, `MESSAGE_ENCRYPTION_KEY` (без них деплой упадёт сразу).
4. Auto Deploy выключен — деплой запускается вручную кнопкой **Deploy** в Coolify.
5. Включить бэкапы Postgres. Копию `MESSAGE_ENCRYPTION_KEY` хранить отдельно: без неё бэкап бесполезен.

CI (`.github/workflows/ci.yml`) на PR и push в `master` гоняет backend-тесты, lint + build фронтенда и сборку Docker-образа. На прод он ничего не выкатывает.

### Фронтенд (React + Vite)

Исходники лежат в `frontend/`. Нужен Node.js 20+.

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173, /api и WebSocket проксируются на :8000
npm run build    # локальная сборка в frontend/dist. В Docker сборку выполняет образ frontend
npm run lint
```

В Docker фронтенд собирается автоматически (multi-stage `Dockerfile`).

---

## API

Все id в API — публичные UUID. Полная документация — в Swagger UI (`/docs`).

### Аутентификация (`/api/v1/auth`)
- `POST /api/v1/auth/register` — регистрация
- `POST /api/v1/auth/login` — получение JWT-токена
- `GET /api/v1/auth/me` — профиль текущего пользователя

### Пользователи (`/api/v1/users`)
- `GET /api/v1/users/search?query=...` — поиск собеседников по имени
- `GET /api/v1/users/me` — свой профиль
- `PATCH /api/v1/users/me` — изменить профиль
- `POST /api/v1/users/me/avatar` / `DELETE /api/v1/users/me/avatar` — загрузить / удалить аватарку
- `POST /api/v1/users/me/change-password` — сменить пароль
- `GET /api/v1/users/{user_uuid}` — публичный профиль пользователя

### Чаты (`/api/v1/chats`)
- `POST /api/v1/chats/direct` — создать личный диалог
- `POST /api/v1/chats/group` — создать групповой чат
- `GET /api/v1/chats` — список чатов текущего пользователя

### Сообщения (`/api/v1/chats/{chat_uuid}/messages`)
- `GET /api/v1/chats/{chat_uuid}/messages?limit=50&before_id=...` — история сообщений (курсорная пагинация)
- `POST /api/v1/chats/{chat_uuid}/messages` — отправка сообщения через HTTP (с рассылкой через WebSocket). Поле `reply_to_id` — ответ на сообщение того же чата
- `PATCH /api/v1/chats/{chat_uuid}/messages/{id}` — редактирование своего сообщения (меняется только текст)
- `DELETE /api/v1/chats/{chat_uuid}/messages/{id}` — удаление своего сообщения: текст стирается из базы, вложения удаляются, участники видят плашку «Сообщение удалено»

---

## WebSocket

Эндпоинт: `wss://intouch.plokhart.xyz/api/v1/ws` (локально — `ws://127.0.0.1:8000/api/v1/ws`)

### Аутентификация
Первым сообщением после подключения клиент отправляет токен:
```json
{ "type": "authenticate", "token": "<ACCESS_TOKEN>" }
```
*(Также поддерживается формат GraphQL-ws: `{"type": "connection_init", "payload": {"token": "<ACCESS_TOKEN>"}}`)*

Ответ сервера: `{"event": "connected", "type": "connection_ack", "user_id": "<uuid>", "username": "..."}`

### Отправка сообщения
```json
{ "action": "send_message", "chat_id": "<chat_uuid>", "content": "Привет! Как дела?" }
```

Все участники чата получают:
```json
{
  "event": "new_message",
  "message": {
    "id": 12,
    "chat_id": "<chat_uuid>",
    "sender_id": "<user_uuid>",
    "sender_username": "alex",
    "content": "Привет! Как дела?",
    "created_at": "2026-10-11T20:45:00.000Z"
  }
}
```

### Индикатор «печатает…»
Клиент, пока пользователь набирает текст, раз в несколько секунд шлёт:
```json
{ "action": "typing", "chat_id": "<chat_uuid>" }
```
Остальные участники получают `{"event": "typing", "chat_id": "...", "user_id": "...", "username": "..."}`. Отдельного события «перестал печатать» нет — клиент гасит индикатор сам, если новых `typing` долго не приходило.

### Редактирование и удаление
Автор правит и удаляет сообщения через HTTP (`PATCH` / `DELETE`), остальные участники получают события:
```json
{ "event": "message_edited", "message_id": 12, "chat_id": "<chat_uuid>", "content": "Новый текст", "edited_at": "..." }
{ "event": "message_deleted", "message_id": 12, "chat_id": "<chat_uuid>", "deleted_at": "..." }
```

### Heartbeat
Отправка: `{"action": "ping"}` → ответ: `{"event": "pong"}`
