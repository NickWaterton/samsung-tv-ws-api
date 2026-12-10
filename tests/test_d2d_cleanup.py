"""Transfer sockets are always closed, and a TV that closes one part way can't hang the sync client."""

import asyncio
import inspect
import json
from unittest.mock import AsyncMock, Mock, patch

import pytest

from samsungframetv.art import SamsungTVArt
from samsungframetv.async_art import SamsungTVAsyncArt

REPLY = {"event": "thumbnail", "conn_info": json.dumps({"ip": "127.0.0.1", "port": "56680", "secured": False})}


def header(length: int) -> bytes:
    data = json.dumps({"num": 0, "total": 1, "fileID": "MY_F0001", "fileType": "jpg", "fileLength": length}).encode()
    return len(data).to_bytes(4, "big") + data


class ShortSocket:
    """sends a header promising 100 bytes, then 10, then closes"""

    def __init__(self) -> None:
        self.data = header(100) + b"x" * 10
        self.close = Mock()
        self.recv_calls = 0

    def recv(self, n: int) -> bytes:
        self.recv_calls += 1
        assert self.recv_calls < 50, "recv loop does not stop on a closed socket"
        out, self.data = self.data[:n], self.data[n:]
        return out


def sync_tv() -> SamsungTVArt:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    tv._send_art_request = Mock(return_value=REPLY)
    return tv


def test_sync_socket_closed_part_way_raises() -> None:
    tv = sync_tv()
    art_socket = ShortSocket()
    tv._open_d2d_socket = Mock(return_value=art_socket)
    with pytest.raises(asyncio.IncompleteReadError) as raised:
        tv.get_thumbnail_list(["MY_F0001"])
    assert raised.value.partial == b"x" * 10
    art_socket.close.assert_called_once()


def test_sync_one_by_one_socket_closed_part_way_raises() -> None:
    tv = sync_tv()
    tv._legacy_api = Mock(return_value=False)
    tv._api_version = "2.03"
    art_socket = ShortSocket()
    tv._open_d2d_socket = Mock(return_value=art_socket)
    with pytest.raises(asyncio.IncompleteReadError):
        tv.get_thumbnail("MY_F0001")
    art_socket.close.assert_called_once()


def test_sync_list_closes_the_socket_when_complete() -> None:
    tv = sync_tv()
    art_socket = ShortSocket()
    art_socket.data = header(3) + b"abc"
    tv._open_d2d_socket = Mock(return_value=art_socket)
    assert tv.get_thumbnail_list(["MY_F0001"]) == {"MY_F0001.jpg": bytearray(b"abc")}
    art_socket.close.assert_called_once()


def test_sync_upload_sends_everything_and_closes() -> None:
    tv = sync_tv()
    tv._send_art_request = Mock(return_value={"conn_info": json.dumps({"ip": "127.0.0.1", "port": "1", "key": "k"})})
    tv.wait_for_response = Mock(return_value={"content_id": "MY_F0002"})
    art_socket = Mock()
    tv._open_d2d_socket = Mock(return_value=art_socket)
    assert tv.upload(b"\xff\xd8" + b"x" * 100, file_type="jpg") == "MY_F0002"
    assert art_socket.sendall.call_count >= 3
    art_socket.send.assert_not_called()
    art_socket.close.assert_called_once()


def test_sync_failed_connect_closes_the_socket() -> None:
    tv = sync_tv()
    created = Mock()
    created.connect.side_effect = OSError("refused")
    with patch("samsungframetv.art.socket.socket", return_value=created):
        with pytest.raises(OSError):
            tv._open_d2d_socket({"ip": "127.0.0.1", "port": "1"})
    created.close.assert_called_once()


def async_tv() -> SamsungTVAsyncArt:
    with patch.object(SamsungTVAsyncArt, "get_token"):
        tv = SamsungTVAsyncArt("127.0.0.1")
    tv._send_art_request = AsyncMock(return_value=REPLY)
    return tv


def writer_mock() -> Mock:
    writer = Mock()
    writer.wait_closed = AsyncMock()
    writer.drain = AsyncMock()
    return writer


@pytest.mark.asyncio
async def test_async_list_closes_and_waits_when_the_read_fails() -> None:
    tv = async_tv()
    reader = Mock()
    reader.readexactly = AsyncMock(side_effect=[header(100)[:4], header(100)[4:], asyncio.IncompleteReadError(b"x", 100)])
    writer = writer_mock()
    tv._open_d2d_connection = AsyncMock(return_value=(reader, writer))
    with pytest.raises(asyncio.IncompleteReadError):
        await tv.get_thumbnail_list(["MY_F0001"])
    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()


@pytest.mark.asyncio
async def test_async_one_by_one_closes_when_the_read_fails() -> None:
    tv = async_tv()
    tv._api_version = "2.03"
    tv._legacy_api = AsyncMock(return_value=False)
    reader = Mock()
    reader.readexactly = AsyncMock(side_effect=[header(100)[:4], header(100)[4:], asyncio.IncompleteReadError(b"x", 100)])
    writer = writer_mock()
    tv._open_d2d_connection = AsyncMock(return_value=(reader, writer))
    with pytest.raises(asyncio.IncompleteReadError):
        await tv.get_thumbnail("MY_F0001")
    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()


@pytest.mark.parametrize("cls", [SamsungTVArt, SamsungTVAsyncArt])
@pytest.mark.parametrize("name", ["get_thumbnail_list", "get_photo_filter_thumbnail_list", "get_thumbnail"])
def test_no_mutable_default_arguments(cls: type, name: str) -> None:
    for parameter in inspect.signature(getattr(cls, name)).parameters.values():
        assert not isinstance(parameter.default, (list, dict, set))
