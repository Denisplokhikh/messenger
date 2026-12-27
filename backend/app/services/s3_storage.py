"""Приватное хранилище. Вложения шифрует вызывающий код до загрузки."""

import asyncio
from functools import cache
from typing import BinaryIO

import boto3
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from app.config import settings


@cache
def _client():
    if not (settings.S3_BUCKET and settings.S3_ACCESS_KEY_ID and settings.S3_SECRET_ACCESS_KEY):
        raise RuntimeError("Set S3_BUCKET, S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY")
    return boto3.session.Session().client(
        "s3",
        endpoint_url=settings.S3_ENDPOINT_URL,
        region_name=settings.S3_REGION,
        aws_access_key_id=settings.S3_ACCESS_KEY_ID,
        aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY,
    )


async def upload_file(key: str, data: bytes | BinaryIO, content_type: str = "application/octet-stream") -> None:
    await asyncio.to_thread(
        _client().put_object, Bucket=settings.S3_BUCKET, Key=key, Body=data, ContentType=content_type
    )


async def download_file(key: str) -> StreamingBody:
    """Читать поток в рабочем потоке и закрывать через with (await download_file(key)) as body."""
    try:
        response = await asyncio.to_thread(_client().get_object, Bucket=settings.S3_BUCKET, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "NoSuchKey":
            raise FileNotFoundError(key) from exc
        raise
    return response["Body"]


async def delete_file(key: str) -> None:
    await asyncio.to_thread(_client().delete_object, Bucket=settings.S3_BUCKET, Key=key)


async def file_exists(key: str) -> bool:
    try:
        await asyncio.to_thread(_client().head_object, Bucket=settings.S3_BUCKET, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in {"404", "NoSuchKey", "NotFound"}:
            return False
        raise
    return True
