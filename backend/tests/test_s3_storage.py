from io import BytesIO
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from app.services import s3_storage as storage


async def test_private_storage(monkeypatch):
    client = Mock()
    monkeypatch.setattr(storage, "_client", lambda: client)
    monkeypatch.setattr(storage.settings, "S3_BUCKET", "test-bucket")
    key = "attachments/example"
    target = {"Bucket": "test-bucket", "Key": key}
    await storage.upload_file(key, b"data")
    client.put_object.assert_called_once_with(**target, Body=b"data", ContentType="application/octet-stream")
    assert await storage.file_exists(key)
    client.head_object.assert_called_once_with(**target)
    client.get_object.return_value = {"Body": StreamingBody(BytesIO(b"data"), 4)}
    with await storage.download_file(key) as body:
        assert body.read() == b"data"
    client.get_object.assert_called_once_with(**target)
    await storage.delete_file(key)
    client.delete_object.assert_called_once_with(**target)

    client.get_object.side_effect = ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
    with pytest.raises(FileNotFoundError):
        await storage.download_file(key)
    client.head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")
    assert not await storage.file_exists(key)
    client.head_object.side_effect = ClientError({"Error": {"Code": "403"}}, "HeadObject")
    with pytest.raises(ClientError):
        await storage.file_exists(key)
