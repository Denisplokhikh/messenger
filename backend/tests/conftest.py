import os
import tempfile
import uuid
from io import BytesIO
from typing import AsyncGenerator

from botocore.exceptions import ClientError
from botocore.response import StreamingBody

# Изолируем тесты локального шифрования от рабочих каталогов.
# Ставим до импорта app: settings читает переменные окружения один раз при импорте.
os.environ["ATTACHMENTS_DIR"] = tempfile.mkdtemp(prefix="messenger-test-attachments-")
# NullPool: тесты гоняют движок в нескольких event loop'ах, пул соединений между ними
# приводит к зависаниям (см. app/database.py)
os.environ["TESTING"] = "1"
import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.main import app
from app.utils.limiter import limiter


@pytest.fixture(autouse=True)
def s3_objects(monkeypatch):
    from app.services import s3_storage

    objects = {}

    class Bucket:
        def put_object(self, *, Bucket, Key, Body, ContentType):
            objects[Key] = Body if isinstance(Body, bytes) else Body.read()

        def get_object(self, *, Bucket, Key):
            if Key not in objects:
                raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
            data = objects[Key]
            return {"Body": StreamingBody(BytesIO(data), len(data))}

        def delete_object(self, *, Bucket, Key):
            objects.pop(Key, None)

    monkeypatch.setattr(s3_storage.settings, "S3_BUCKET", "test-bucket")
    monkeypatch.setattr(s3_storage.settings, "S3_ACCESS_KEY_ID", "test")
    monkeypatch.setattr(s3_storage.settings, "S3_SECRET_ACCESS_KEY", "test")
    monkeypatch.setattr(s3_storage.boto3.session.Session, "client", lambda *a, **kw: Bucket())
    clear_client = s3_storage._client.cache_clear
    clear_client()
    yield objects
    clear_client()


@pytest.fixture(scope="session", autouse=True)
def disable_limiter():
    """Отключаем rate limiting на время тестов, чтобы запросы не блокировались."""
    limiter.enabled = False
    yield
    limiter.enabled = True


@pytest.fixture(autouse=True)
async def dispose_redis():
    yield
    from app.services.event_bus import redis_client

    await redis_client.aclose()


@pytest.fixture(autouse=True)
async def dispose_engine():
    """Очищаем пул соединений SQLAlchemy между тестами, чтобы избежать конфликтов event loop."""
    yield
    from app.database import engine

    await engine.dispose()


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """Асинхронный HTTP-клиент для вызова эндпоинтов FastAPI."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


@pytest.fixture
def sync_client():
    """Синхронный TestClient (удобен для тестирования WebSocket)."""
    with TestClient(app) as tc:
        yield tc


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Сессия базы данных."""
    async with AsyncSessionLocal() as session:
        yield session


@pytest.fixture
async def create_user(client: AsyncClient):
    """Фабрика для создания уникального пользователя и получения его токена."""

    async def _create(username: str | None = None):
        uid = uuid.uuid4().hex[:8]
        u_name = username or f"user_{uid}"
        data = {
            "username": u_name,
            "email": f"{u_name}@example.com",
            "password": "valid_password_123",
        }
        resp = await client.post("/api/v1/auth/register", json=data)
        assert resp.status_code == 201, resp.text
        user_data = resp.json()

        # Логинимся и забираем токен
        login_resp = await client.post(
            "/api/v1/auth/login",
            data={"username": data["username"], "password": data["password"]},
        )
        token = login_resp.json()["access_token"]
        return {
            "id": user_data["id"],
            "username": data["username"],
            "token": token,
            "headers": {"Authorization": f"Bearer {token}"},
            "password": data["password"],
        }

    return _create


@pytest.fixture
async def create_direct_chat(client: AsyncClient):
    """Фабрика: создаёт личный чат между двумя пользователями и возвращает его id."""

    async def _create(user1: dict, user2: dict) -> int:
        resp = await client.post(
            "/api/v1/chats/direct",
            json={"recipient_id": user2["id"]},
            headers=user1["headers"],
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["id"]

    return _create
