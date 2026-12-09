"""Art 'error' events are decoded into named exceptions (codes from the decompiled art app)."""

import json
from typing import Any, Dict
from unittest.mock import AsyncMock, Mock, patch

import pytest

from samsungframetv import exceptions, helper
from samsungframetv.art import SamsungTVArt
from samsungframetv.async_art import SamsungTVAsyncArt
from samsungframetv.exceptions import ArtErrorCode

from .const import D2D_SERVICE_MESSAGE_SEND_IMAGE_ERROR


def error_2022(code: str, request: str = "change_matte") -> Dict[str, Any]:
    return {"request_id": "abc", "event": "error", "error_code": code,
            "request_data": json.dumps({"request": request, "id": "abc", "request_id": "abc"})}


def error_2021(code: str, request: str = "select_image") -> Dict[str, Any]:
    return {"id": "abc", "event": "error", "error_code": code, "target_client_id": "client",
            "request_data": json.dumps({"request": request, "id": "abc"})}


@pytest.mark.parametrize(
    "code, error_class",
    [
        ("-1", exceptions.ArtError),
        ("-2", exceptions.ArtPermissionError),
        ("-5", exceptions.ArtError),
        ("-6", exceptions.ArtInvalidRequestError),
        ("-7", exceptions.ArtInvalidRequestError),
        ("-8", exceptions.ArtPermissionError),
        ("-9", exceptions.ArtNotSupportedError),
        ("-10", exceptions.ArtTemporarilyUnavailableError),
        ("-11", exceptions.ArtStorageFullError),
        ("-12", exceptions.ArtTemporarilyUnavailableError),
        ("-14", exceptions.ArtStorageFullError),
    ],
)
def test_code_gives_named_error(code: str, error_class: type) -> None:
    error = helper.art_error_from_reply(error_2022(code))
    assert type(error) is error_class
    assert error.code == int(code)
    assert error.error == ArtErrorCode(int(code))
    assert error.request == "change_matte"
    assert error.request_id == "abc"
    # older code matched on the message and caught ResponseError
    assert isinstance(error, exceptions.ResponseError)
    assert "change_matte request failed with error number {}".format(code) in str(error)
    assert ArtErrorCode(int(code)).name in str(error)


def test_every_code_has_a_description() -> None:
    assert set(exceptions.ART_ERROR_DESCRIPTIONS) == set(ArtErrorCode)


def test_2021_shape_uses_id() -> None:
    error = helper.art_error_from_reply(error_2021("-9", "get_artmode_settings"))
    assert isinstance(error, exceptions.ArtNotSupportedError)
    assert error.request == "get_artmode_settings"
    assert error.request_id == "abc"
    assert "does not support" in str(error)


def test_unknown_code_keeps_the_number() -> None:
    error = helper.art_error_from_reply(error_2022("-99"))
    assert type(error) is exceptions.ArtError
    assert error.code == -99
    assert error.error is None
    assert str(error) == "change_matte request failed with error number -99"


def test_unreadable_code_and_request_data() -> None:
    error = helper.art_error_from_reply({"event": "error", "error_code": "bad", "request_data": "not json"})
    assert error.error is ArtErrorCode.SYSTEM_FAIL
    assert error.request is None
    assert error.request_data == {}


def test_recorded_send_image_error() -> None:
    data = json.loads(json.loads(D2D_SERVICE_MESSAGE_SEND_IMAGE_ERROR)["data"])
    error = helper.art_error_from_reply(data)
    assert error.error is ArtErrorCode.SYSTEM_FAIL
    assert error.request == "send_image"
    assert error.request_data["matte_id"] == "modern_apricot"


@pytest.mark.asyncio
async def test_async_request_raises_named_error() -> None:
    with patch.object(SamsungTVAsyncArt, "get_token"):
        tv = SamsungTVAsyncArt("127.0.0.1")
    tv.pending_requests["abc"] = Mock(done=Mock(return_value=True))
    reply = {"event": "d2d_service_message", "data": json.dumps(error_2022("-11", "send_image"))}
    with patch("samsungframetv.async_art.asyncio.wait_for", new=AsyncMock(return_value=reply)):
        with pytest.raises(exceptions.ArtStorageFullError) as raised:
            await tv.wait_for_response("abc")
    assert raised.value.request == "send_image"


def test_sync_request_raises_named_error() -> None:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    with patch.object(SamsungTVArt, "get_websocket_message", return_value=error_2021("-10")):
        with pytest.raises(exceptions.ArtTemporarilyUnavailableError) as raised:
            tv.wait_for_response(None, "abc")
    assert raised.value.code == -10


def test_sync_set_artmode_error_names_the_request() -> None:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    tv.send_command = Mock()  # type: ignore[method-assign]

    def reply(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        request_id = json.loads(tv.send_command.call_args.args[0].params["data"])["id"]
        return {"request_id": request_id, "event": "error", "error_code": "-2"}

    with patch.object(SamsungTVArt, "get_websocket_message", side_effect=reply):
        with pytest.raises(exceptions.ArtPermissionError, match="set_artmode_status.*terms"):
            tv.set_artmode("on")
