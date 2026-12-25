"""Tests for file helpers."""

import base64
from unittest.mock import AsyncMock

import pytest

from grocy_mcp.core.files import file_delete, file_download_data, file_upload_data
from grocy_mcp.exceptions import GrocyValidationError


async def test_file_download_data_encodes_content_base64():
    client = AsyncMock()
    client.download_file.return_value = (b"hello", "text/plain")

    result = await file_download_data(client, "productpictures", "milk.jpg")

    assert result["group"] == "productpictures"
    assert result["file_name"] == "milk.jpg"
    assert result["content_type"] == "text/plain"
    assert base64.b64decode(result["content_base64"].encode("ascii")) == b"hello"


async def test_file_upload_data_decodes_base64():
    client = AsyncMock()
    content_base64 = base64.b64encode(b"hello").decode("ascii")

    result = await file_upload_data(client, "productpictures", "milk.jpg", content_base64)

    client.upload_file.assert_awaited_once()
    assert result == {"group": "productpictures", "file_name": "milk.jpg", "uploaded": True}


@pytest.mark.parametrize("file_name", ["So\u00dfe.jpg", ""])
async def test_a_file_name_grocy_cannot_take_sends_nothing(file_name):
    client = AsyncMock()
    for call in (
        file_download_data(client, "productpictures", file_name),
        file_upload_data(client, "productpictures", file_name, "aGVsbG8="),
        file_delete(client, "productpictures", file_name),
    ):
        with pytest.raises(GrocyValidationError):
            await call
    assert not client.mock_calls
