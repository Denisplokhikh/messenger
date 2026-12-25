from uuid import UUID
import json
import redis.asyncio as redis
from collections.abc import Sequence

from app.config import settings

CHANNEL = "messenger:events"

redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True) 

async def _publish_raw(payload: str) -> None:
    await redis_client.publish(CHANNEL, payload)

def encode_event(event: dict, user_ids: Sequence[UUID]) -> str:
    recipients = [str(user_id) for user_id in user_ids]
    payload = {"recipients":recipients,"event":event}
    return json.dumps(payload,ensure_ascii=False)

def decode_event(payload: str) -> tuple[dict, list[UUID]]:
    result = json.loads(payload)
    event = result["event"]
    recipients = [UUID(recipient) for recipient in result["recipients"]]
    return (event, recipients)