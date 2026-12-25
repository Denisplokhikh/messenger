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
CHANNEL = "messenger:events"

_listener_task: asyncio.Task[None] | None = None
redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True) 

async def _publish_raw(payload: str) -> int:

    return await redis_client.publish(CHANNEL, payload)

def encode_event(event: dict, user_ids: Sequence[UUID]) -> str:
    recipients = [str(user_id) for user_id in user_ids]
    payload = {"recipients":recipients,"event":event}
    return json.dumps(payload,ensure_ascii=False)

def decode_event(payload: str) -> tuple[dict, list[UUID]]:
    result = json.loads(payload)
    event = result["event"]
    recipients = [UUID(recipient) for recipient in result["recipients"]]
    return (event, recipients)

async def broadcast(event: dict, user_ids: Sequence[UUID]) -> None:
    if len(user_ids) == 0:
        return

    payload = encode_event(event, user_ids)
    try:
        subs = await _publish_raw(payload)
        if subs > 0:
            return
    except RedisError:
        logger.warning("Redis publish failed, falling back to local broadcast", exc_info=True)

    await manager.broadcast_to_users(event, list(user_ids))

async def _listen() -> None:

    async with redis_client.pubsub() as pubsub:
        await pubsub.subscribe(CHANNEL)

        async for message in pubsub.listen():
            if message["type"]!="message":
                continue
            try:
                event, user_ids = decode_event(message["data"])
            
            except(ValueError, KeyError, TypeError):
                logger.warning("Invalid Redis event, skipping", exc_info=True)
                continue
            await manager.broadcast_to_users(event, user_ids)

async def _listen_forever() -> None:
    delay = 0.5
    while True:
        started_at = time.monotonic()
        try:
            await _listen()
        except RedisError:
            if time.monotonic() - started_at > 10:
                delay = 0.5

            logger.warning("Redis connection lost, retrying in %s seconds",delay,exc_info=True)   
            await asyncio.sleep(delay)
            delay = min(delay * 2, 5)
            