from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "FastAPI Messenger"
    DEBUG: bool = True

    # Database
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "messenger_db"
    MIGRATE_ON_STARTUP: bool = True

    REDIS_URL: str = "redis://127.0.0.1:6379/0"

    S3_ENDPOINT_URL: str = "https://storage.yandexcloud.net"
    S3_REGION: str = "ru-central1"
    S3_BUCKET: str = ""
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""

    # AI
    AI_API_KEY: str = ""
    AI_BASE_URL: str = "https://opencode.ai/inference/go/openai/v1"
    AI_MODEL: str = "deepseek-v4.1-flash"
    AI_TIMEOUT_SECONDS: float = 30.0

    # Тесты используют один движок сразу в нескольких event loop'ах (pytest-asyncio и
    # поток TestClient), а пул соединений между loop'ами шарить нельзя — см. app/database.py
    TESTING: bool = False

    # Security & JWT
    SECRET_KEY: str = "supersecretjwtsecretkeyreplaceinproduction987654321"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 1 day

    # Ключ Fernet для шифрования сообщений в БД. Дефолта нет специально:
    # без ключа приложение не стартует, а потеря ключа = потеря всех сообщений.
    MESSAGE_ENCRYPTION_KEY: str
    # Отдельный ключ AES-256-GCM для файлов вложений (32 байта в urlsafe base64), тоже без дефолта
    ATTACHMENT_ENCRYPTION_KEY: str
    MAX_ATTACHMENT_BYTES: int = 50 * 1024 * 1024
    MAX_ATTACHMENTS_PER_MESSAGE: int = 10
    ATTACHMENTS_DIR: Path = Path(__file__).resolve().parent.parent / "attachments"

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )


settings = Settings()
