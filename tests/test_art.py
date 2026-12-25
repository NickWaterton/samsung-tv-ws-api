"""Tests for art module."""

import json
from unittest.mock import AsyncMock, Mock, patch

import pytest

from samsungframetv import exceptions
from samsungframetv.art import SamsungTVArt
from samsungframetv.async_art import SamsungTVAsyncArt
from samsungframetv.remote import SamsungTVWS

from .const import (
    D2D_SERVICE_MESSAGE_AVAILABLE_SAMPLE,
    D2D_SERVICE_MESSAGE_SEND_IMAGE_ERROR,
    MS_CHANNEL_CONNECT_SAMPLE,
    MS_CHANNEL_DISCONNECT_SAMPLE,
    MS_CHANNEL_READY_SAMPLE,
)

REQUEST_UUID = "07e72228-7110-4655-aaa6-d81b5188c219"

SET_ARTMODE_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"set_artmode_status\\", \\"value\\": \\"on\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
AVAILABLE_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"get_content_list\\", \\"category\\": null, \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
CHANGE_MATTE_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"change_matte\\", \\"content_id\\": \\"test\\", \\"matte_id\\": \\"none\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
CONTENT_MATTE_LIST_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"get_content_matte_list\\", \\"category_id\\": \\"MY-C0002\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
GET_ART_PICTURE_MODE_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"get_art_picture_mode\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
SET_ART_PICTURE_MODE_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"set_art_picture_mode\\", \\"art_picture_mode\\": 2, \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
RESET_BRIGHTNESS_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"reset_brightness\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
AVAILABLE_SLIDESHOW_INTERVALS_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"get_available_slideshow_intervals\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
MYPHOTO_AVAILABLE_MEMORY_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"get_myphoto_available_memory\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}"}}'
)
SEND_IMAGE_PAYLOAD = (
    '{"method": "ms.channel.emit", "params": {"event": "art_app_request", "to": "host", "data": "{\\"request\\": \\"send_image\\", \\"file_type\\": \\"png\\", \\"request_id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\", \\"conn_info\\": {\\"d2d_mode\\": \\"socket\\", \\"connection_id\\": 4091151321, \\"id\\": \\"07e72228-7110-4655-aaa6-d81b5188c219\\"}, \\"image_date\\": \\"2023:05:02 15:06:39\\", \\"matte_id\\": \\"none\\", \\"portrait_matte_id\\": \\"shadowbox_polar\\", \\"file_size\\": 0}"}}'
)


def d2d_reply(request_uuid: str = REQUEST_UUID, sample: str = "", **data) -> str:
    """Build a d2d_service_message reply correlated with request_uuid.

    The art requests wait for a reply carrying their id, so fixtures recorded
    with another id are rewritten to use request_uuid.
    """
    if sample:
        message = json.loads(sample)
        inner = json.loads(message["data"])
        inner["id"] = request_uuid
        message["data"] = json.dumps(inner)
        return json.dumps(message)
    data.setdefault("event", "*")
    data["id"] = request_uuid
    return json.dumps({"data": json.dumps(data), "event": "d2d_service_message"})


def test_create_connection_from_remote() -> None:
    connection = Mock()
    with patch(
        "samsungframetv.connection.websocket.create_connection"
    ) as connection_class, patch(
        "samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID
    ):
        connection_class.return_value = connection
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(),
        ]

        tv_art = SamsungTVWS("127.0.0.1").art()
        tv_art.set_artmode("on")

        connection_class.assert_called_once_with(
            "ws://127.0.0.1:8001/api/v2/channels/com.samsung.art-app?name=U2Ftc3VuZ1R2UmVtb3Rl",
            5,
            sslopt={},
            connection="Connection: Upgrade",
        )


def test_create_connection_direct() -> None:
    connection = Mock()
    with patch(
        "samsungframetv.connection.websocket.create_connection"
    ) as connection_class, patch(
        "samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID
    ):
        connection_class.return_value = connection
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(),
        ]

        tv_art = SamsungTVArt("127.0.0.1")
        tv_art.set_artmode("on")

        connection_class.assert_called_once_with(
            "ws://127.0.0.1:8001/api/v2/channels/com.samsung.art-app?name=U2Ftc3VuZ1R2UmVtb3Rl",
            None,
            sslopt={},
            connection="Connection: Upgrade",
        )


def test_set_artmode(connection: Mock) -> None:
    """Ensure simple data can be parsed."""
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(),
        ]
        tv_art = SamsungTVArt("127.0.0.1")
        tv_art.set_artmode("on")

        connection.send.assert_called_once_with(SET_ARTMODE_PAYLOAD)


def test_set_available(connection: Mock) -> None:
    """Ensure simple data can be parsed."""
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            MS_CHANNEL_DISCONNECT_SAMPLE,
            d2d_reply(sample=D2D_SERVICE_MESSAGE_AVAILABLE_SAMPLE),
        ]
        tv_art = SamsungTVArt("127.0.0.1")
        content = tv_art.available()

        assert content[0]["content_id"] == "MY_F0011"
        connection.send.assert_called_once_with(AVAILABLE_PAYLOAD)


def test_change_matte(connection: Mock) -> None:
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(event="matte_changed"),
        ]
        tv_art = SamsungTVArt("127.0.0.1")
        tv_art.change_matte("test", "none")

        connection.send.assert_called_once_with(CHANGE_MATTE_PAYLOAD)


def test_get_content_matte_list(connection: Mock) -> None:
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        content_mattes = [
            {"content_id": "MY-F0001", "matte_id": "shadowbox_polar", "portrait_matte_id": "none"},
            {"content_id": "MY-F0002", "matte_id": "none", "portrait_matte_id": "none"},
        ]
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(content_matte_list=json.dumps(content_mattes)),
        ]
        tv_art = SamsungTVArt("127.0.0.1")
        result = tv_art.get_content_matte_list("MY-C0002")

        assert result == content_mattes
        connection.send.assert_called_once_with(CONTENT_MATTE_LIST_PAYLOAD)


def test_get_art_picture_mode(connection: Mock) -> None:
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(art_picture_mode=2),
        ]
        tv_art = SamsungTVArt("127.0.0.1")

        assert tv_art.get_art_picture_mode() == 2
        connection.send.assert_called_once_with(GET_ART_PICTURE_MODE_PAYLOAD)


def test_set_art_picture_mode(connection: Mock) -> None:
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(value="2"),
        ]
        tv_art = SamsungTVArt("127.0.0.1")
        tv_art.set_art_picture_mode(2)

        connection.send.assert_called_once_with(SET_ART_PICTURE_MODE_PAYLOAD)


def test_reset_brightness(connection: Mock) -> None:
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(brightness_value="7"),
        ]
        tv_art = SamsungTVArt("127.0.0.1")

        assert tv_art.reset_brightness() == "7"
        connection.send.assert_called_once_with(RESET_BRIGHTNESS_PAYLOAD)


def test_get_available_slideshow_intervals(connection: Mock) -> None:
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(slideshow_interval=json.dumps(["3", "15", "60", "720", "1440", "10080"])),
        ]
        tv_art = SamsungTVArt("127.0.0.1")

        assert tv_art.get_available_slideshow_intervals() == ["3", "15", "60", "720", "1440", "10080"]
        connection.send.assert_called_once_with(AVAILABLE_SLIDESHOW_INTERVALS_PAYLOAD)


def test_get_myphoto_available_memory(connection: Mock) -> None:
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(available_memory_byte=123456789, is_system_memory_insufficient=False),
        ]
        tv_art = SamsungTVArt("127.0.0.1")

        assert tv_art.get_myphoto_available_memory() == {
            "available_memory_byte": 123456789,
            "is_system_memory_insufficient": False,
        }
        connection.send.assert_called_once_with(MYPHOTO_AVAILABLE_MEMORY_PAYLOAD)


def test_send_image_failure(connection: Mock) -> None:
    """Ensure send_image failure raises error and doesn't hang indefinitely."""
    with patch("samsungframetv.art.uuid.uuid4", return_value=REQUEST_UUID), patch(
        "samsungframetv.art.random.randrange", return_value=4091151321
    ):
        connection.recv.side_effect = [
            MS_CHANNEL_CONNECT_SAMPLE,
            MS_CHANNEL_READY_SAMPLE,
            d2d_reply(sample=D2D_SERVICE_MESSAGE_SEND_IMAGE_ERROR),
        ]
        tv_art = SamsungTVArt("127.0.0.1")
        tv_art._api_version = "4.3.4.0"     # D2D socket upload, skip the api_version request

        with pytest.raises(
            exceptions.ResponseError,
            match="send_image request failed with error number -1",
        ):
            tv_art.upload(
                b"", file_type="png", matte="none", date="2023:05:02 15:06:39"
            )

        connection.send.assert_called_once_with(SEND_IMAGE_PAYLOAD)


def _sync_upload_tv() -> tuple[SamsungTVArt, Mock]:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    tv._api_version = "4.3.4.0"
    tv._send_art_request = Mock(
        return_value={"conn_info": json.dumps({"ip": "127.0.0.1", "port": "1", "key": "k"})}
    )
    tv.wait_for_response = Mock(return_value={"content_id": "MY_F0001"})
    art_socket = Mock()
    tv._open_d2d_socket = Mock(return_value=art_socket)
    return tv, art_socket


def _async_upload_tv() -> tuple[SamsungTVAsyncArt, Mock]:
    with patch.object(SamsungTVAsyncArt, "get_token"):
        tv = SamsungTVAsyncArt("127.0.0.1", port=8002, token="token")
    tv._api_version = "4.3.4.0"
    tv._send_art_request = AsyncMock(
        return_value={"conn_info": json.dumps({"ip": "127.0.0.1", "port": "1", "key": "k"})}
    )
    tv._wait_for_image_added = AsyncMock(return_value={"content_id": "MY_F0001"})
    writer = Mock()
    writer.drain = AsyncMock()
    writer.wait_closed = AsyncMock()
    tv._open_d2d_connection = AsyncMock(return_value=(Mock(), writer))
    return tv, writer


@pytest.mark.parametrize(
    "size,expected_chunks",
    [(0, 0), (16, 1), (32, 2), (19, 2)],
    ids=["empty", "exact-1x", "exact-2x", "non-multiple"],
)
def test_sync_upload_bytes_chunker_never_emits_empty_chunk(size: int, expected_chunks: int) -> None:
    tv, art_socket = _sync_upload_tv()
    payload = bytes(range(256))[:size]
    assert tv.upload(payload, file_type="jpg", CHUNK_SIZE=16) == "MY_F0001"

    # First two sendall calls are the 4-byte header length and JSON header.
    body_chunks = [call.args[0] for call in art_socket.sendall.call_args_list[2:]]
    assert len(body_chunks) == expected_chunks
    assert b"" not in body_chunks
    assert b"".join(body_chunks) == payload


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "size,expected_chunks",
    [(0, 0), (16, 1), (32, 2), (19, 2)],
    ids=["empty", "exact-1x", "exact-2x", "non-multiple"],
)
async def test_async_upload_bytes_chunker_never_emits_empty_chunk(size: int, expected_chunks: int) -> None:
    tv, writer = _async_upload_tv()
    payload = bytes(range(256))[:size]
    assert await tv.upload(payload, file_type="jpg", CHUNK_SIZE=16) == "MY_F0001"

    # First two write calls are the 4-byte header length and JSON header.
    body_chunks = [call.args[0] for call in writer.write.call_args_list[2:]]
    assert len(body_chunks) == expected_chunks
    assert writer.drain.await_count == expected_chunks
    assert b"" not in body_chunks
    assert b"".join(body_chunks) == payload


def _assert_send_image_portrait_matte(
    req: dict[str, object], *, matte_id: str, expected_portrait: str | None
) -> None:
    keys = list(json.loads(json.dumps(req)).keys())
    assert req["matte_id"] == matte_id
    assert req["file_size"] == 3
    if expected_portrait is None:
        assert "portrait_matte_id" not in req
        assert keys.index("matte_id") == keys.index("file_size") - 1
    else:
        assert req["portrait_matte_id"] == expected_portrait
        assert keys.index("matte_id") == keys.index("portrait_matte_id") - 1
        assert keys.index("portrait_matte_id") == keys.index("file_size") - 1


def test_sync_upload_portrait_matte_optional() -> None:
    # Default preserves "shadowbox_polar", wait_for_event kwarg, and JSON key order
    tv, _ = _sync_upload_tv()
    tv.upload(b"img", file_type="jpg", matte="none")
    assert tv._send_art_request.call_args.kwargs == {"wait_for_event": "ready_to_use"}
    _assert_send_image_portrait_matte(
        tv._send_art_request.call_args.args[0],
        matte_id="none",
        expected_portrait="shadowbox_polar",
    )

    # Explicit "none" and "" preserve "none"
    for value in ("none", ""):
        tv, _ = _sync_upload_tv()
        tv.upload(b"img", file_type="jpg", matte="none", portrait_matte=value)
        assert tv._send_art_request.call_args.kwargs == {"wait_for_event": "ready_to_use"}
        _assert_send_image_portrait_matte(
            tv._send_art_request.call_args.args[0],
            matte_id="none",
            expected_portrait="none",
        )

    # Explicit None omits portrait_matte_id while preserving matte_id, file_size, and key order
    for matte in ("none", "modern_warm"):
        tv, _ = _sync_upload_tv()
        tv.upload(b"img", file_type="jpg", matte=matte, portrait_matte=None)
        assert tv._send_art_request.call_args.kwargs == {"wait_for_event": "ready_to_use"}
        _assert_send_image_portrait_matte(
            tv._send_art_request.call_args.args[0],
            matte_id=matte,
            expected_portrait=None,
        )


@pytest.mark.asyncio
async def test_async_upload_portrait_matte_optional() -> None:
    # Default preserves "shadowbox_polar" and JSON key order
    tv, _ = _async_upload_tv()
    await tv.upload(b"img", file_type="jpg", matte="none")
    _assert_send_image_portrait_matte(
        tv._send_art_request.await_args.args[0],
        matte_id="none",
        expected_portrait="shadowbox_polar",
    )

    # Explicit "none" and "" preserve "none"
    for value in ("none", ""):
        tv, _ = _async_upload_tv()
        await tv.upload(b"img", file_type="jpg", matte="none", portrait_matte=value)
        _assert_send_image_portrait_matte(
            tv._send_art_request.await_args.args[0],
            matte_id="none",
            expected_portrait="none",
        )

    # Explicit None omits portrait_matte_id while preserving matte_id, file_size, and key order
    for matte in ("none", "modern_warm"):
        tv, _ = _async_upload_tv()
        await tv.upload(b"img", file_type="jpg", matte=matte, portrait_matte=None)
        _assert_send_image_portrait_matte(
            tv._send_art_request.await_args.args[0],
            matte_id=matte,
            expected_portrait=None,
        )
