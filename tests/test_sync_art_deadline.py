"""Sync art requests wait a bounded time in all, even when other messages keep arriving."""

import itertools
from typing import Any, Dict, Iterator
from unittest.mock import Mock, patch

import pytest

from samsungframetv import art, exceptions
from samsungframetv.art import SamsungTVArt

OTHER_EVENT = {"event": "art_mode_changed", "status": "on"}


def tv(timeout: Any = None) -> SamsungTVArt:
    return SamsungTVArt("127.0.0.1", port=8002, token="token", timeout=timeout)


def clock(step: float) -> Iterator[float]:
    """time.monotonic() that moves on by step seconds on every call"""
    return itertools.count(1000.0, step)


def test_unrelated_events_do_not_extend_the_wait() -> None:
    art_tv = tv()
    art_tv.get_websocket_message = Mock(return_value=OTHER_EVENT)  # type: ignore[method-assign]
    with patch("samsungframetv.art.time.monotonic", side_effect=clock(1.0)):
        with pytest.raises(exceptions.ArtRequestTimeoutError):
            art_tv.wait_for_response(None, "mine")
    # one message a second, gave up after ART_RESPONSE_TIMEOUT
    assert art_tv.get_websocket_message.call_count < art.ART_RESPONSE_TIMEOUT + 2


def test_wait_is_bounded_without_a_connection_timeout() -> None:
    art_tv = tv(timeout=None)
    art_tv.get_websocket_message = Mock(side_effect=exceptions.TimeoutError("Websocket Time out"))  # type: ignore[method-assign]
    with pytest.raises(exceptions.ArtRequestTimeoutError) as raised:
        art_tv.wait_for_response(None, "mine")
    assert 0 < art_tv.get_websocket_message.call_args.kwargs["timeout"] <= art.ART_RESPONSE_TIMEOUT
    # still caught by code written for the old errors
    assert isinstance(raised.value, exceptions.TimeoutError)
    assert isinstance(raised.value, AssertionError)


def test_longer_connection_timeout_is_kept() -> None:
    art_tv = tv(timeout=20)
    art_tv.get_websocket_message = Mock(side_effect=exceptions.TimeoutError("Websocket Time out"))  # type: ignore[method-assign]
    with pytest.raises(exceptions.ArtRequestTimeoutError):
        art_tv.wait_for_response(None, "mine")
    assert art_tv.get_websocket_message.call_args.kwargs["timeout"] > art.ART_RESPONSE_TIMEOUT


def test_reply_after_other_events_is_returned() -> None:
    art_tv = tv()
    reply: Dict[str, Any] = {"event": "get_artmode_status", "id": "mine", "value": "on"}
    art_tv.get_websocket_message = Mock(side_effect=[OTHER_EVENT, OTHER_EVENT, reply])  # type: ignore[method-assign]
    assert art_tv.wait_for_response(None, "mine") == reply


def test_message_timeout_is_set_and_restored() -> None:
    art_tv = tv(timeout=3)
    art_tv.connection = Mock()
    art_tv.connection.recv.return_value = '{"event": "ms.channel.ready"}'
    art_tv.get_websocket_message(timeout=1.5)
    assert [c.args for c in art_tv.connection.settimeout.call_args_list] == [(1.5,), (3,)]


def test_set_artmode_gives_up_when_only_other_events_arrive() -> None:
    art_tv = tv()
    art_tv.send_command = Mock()  # type: ignore[method-assign]
    art_tv.get_websocket_message = Mock(return_value={"event": "art_mode_changed", "status": "off"})  # type: ignore[method-assign]
    with patch("samsungframetv.art.time.monotonic", side_effect=clock(1.0)):
        assert art_tv.set_artmode("on") is False


def test_upload_returns_none_when_the_tv_does_not_confirm() -> None:
    art_tv = tv()
    art_tv.connection = Mock()
    art_tv._legacy_api = Mock(return_value=True)  # type: ignore[method-assign]
    art_tv.wait_for_response = Mock(side_effect=exceptions.ArtRequestTimeoutError("no answer"))  # type: ignore[method-assign]
    assert art_tv.upload(b"\xff\xd8 jpeg", file_type="jpg", timeout=7) is None
    assert art_tv.wait_for_response.call_args.kwargs["timeout"] == 7


def test_transfer_socket_has_a_timeout() -> None:
    art_tv = tv(timeout=None)
    with patch("samsungframetv.art.socket.socket") as socket_class:
        art_tv._open_d2d_socket({"ip": "127.0.0.1", "port": "1234"}, secured=False)
    socket_class.return_value.settimeout.assert_called_once_with(art.D2D_SOCKET_TIMEOUT)
