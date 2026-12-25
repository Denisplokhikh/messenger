# Шина событий: позволяет разным процессам/инстансам приложения
# обмениваться событиями (например, новыми сообщениями) через Redis Pub/Sub.
# Каждый инстанс подписан на общий канал и доставляет событие своим
# WebSocket-клиентам через ConnectionManager.
import asyncio
from uuid import UUID
import json
import logging
import redis.asyncio as redis
from collections.abc import Sequence
from app.services.connection_manager import manager
from app.config import settings
from redis.exceptions import RedisError
import time

logger = logging.getLogger(__name__)

# Имя единого Redis-канала для всех событий приложения.
CHANNEL = "messenger:events"

# Фоновая задача-слушатель Redis (создаётся в start(), отменяется в stop()).
_listener_task: asyncio.Task[None] | None = None
# Асинхронный клиент Redis; decode_responses=True — ответы приходят как строки.
redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True) 


async def _publish_raw(payload: str) -> int:
    """Публикует сырую строку в Redis-канал и возвращает число подписчиков."""
    return await redis_client.publish(CHANNEL, payload)

def encode_event(event: dict, user_ids: Sequence[UUID]) -> str:
    """Сериализует событие и список получателей в JSON-строку для отправки в Redis."""
    recipients = [str(user_id) for user_id in user_ids]
    payload = {"recipients":recipients,"event":event}
    return json.dumps(payload,ensure_ascii=False)

def decode_event(payload: str) -> tuple[dict, list[UUID]]:
    """Разбирает JSON из Redis обратно в событие и список UUID получателей."""
    result = json.loads(payload)
    event = result["event"]
    recipients = [UUID(recipient) for recipient in result["recipients"]]
    return (event, recipients)

async def broadcast(event: dict, user_ids: Sequence[UUID]) -> None:
    """Широковещательная отправка события указанным пользователям.

    Пытается опубликовать событие в Redis, чтобы его получили все инстансы.
    Если подписчиков в Redis нет (или Redis недоступен) — доставляет событие
    локально через ConnectionManager текущего процесса как fallback.
    """
    if len(user_ids) == 0:
        return

    payload = encode_event(event, user_ids)
    try:
        subs = await _publish_raw(payload)
        if subs > 0:
            # Событие уже приняли подписчики — доставкой займётся _listen().
            return
    except RedisError:
        # Redis упал — не роняем запрос, а рассылаем локально.
        logger.warning("Redis publish failed, falling back to local broadcast", exc_info=True)

    await manager.broadcast_to_users(event, list(user_ids))

async def _listen() -> None:
    """Подписывается на канал Redis и доставляет входящие события локальным клиентам."""
    async with redis_client.pubsub() as pubsub:
        await pubsub.subscribe(CHANNEL)

        async for message in pubsub.listen():
            # Служебные сообщения (например, подтверждение подписки) игнорируем.
            if message["type"]!="message":
                continue
            try:
                event, user_ids = decode_event(message["data"])
            
            except(ValueError, KeyError, TypeError):
                # Битый payload не должен ронять слушатель — пропускаем.
                logger.warning("Invalid Redis event, skipping", exc_info=True)
                continue
            await manager.broadcast_to_users(event, user_ids)

async def _listen_forever() -> None:
    """Бесконечный цикл слушателя с переподключением и экспоненциальной задержкой."""
    delay = 0.5  # начальная пауза перед переподключением, секунды
    while True:
        started_at = time.monotonic()
        try:
            await _listen()
        except RedisError:
            # Если соединение проработало достаточно долго (>10с),
            # сбрасываем задержку к начальному значению.
            if time.monotonic() - started_at > 10:
                delay = 0.5

            logger.warning("Redis connection lost, retrying in %s seconds",delay,exc_info=True)   
            await asyncio.sleep(delay)
            # Экспоненциальный рост задержки с потолком в 5 секунд.
            delay = min(delay * 2, 5)

async def start() -> None:
    """Запускает фонового слушателя (идемпотентно: повторный вызов ничего не делает)."""
    global _listener_task
    if _listener_task is not None and not _listener_task.done():
        return

    _listener_task = asyncio.create_task(_listen_forever())

async def stop() -> None:
    """Останавливает слушатель и закрывает соединение с Redis (graceful shutdown)."""
    global _listener_task
    if _listener_task is not None:
        _listener_task.cancel()

        try:
            await _listener_task
        except asyncio.CancelledError:
            # Ожидаемое исключение при отмене задачи — просто игнорируем.
            pass
        _listener_task = None

    await redis_client.aclose()