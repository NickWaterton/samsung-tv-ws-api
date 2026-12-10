"""Every library error is a SamsungTVError, and set_strict_errors() drops the legacy AssertionError base."""

from typing import Iterator
from unittest.mock import AsyncMock, Mock, patch

import pytest

from samsungframetv import async_art, exceptions
from samsungframetv.art import SamsungTVArt
from samsungframetv.async_art import SamsungTVAsyncArt


@pytest.fixture
def strict() -> Iterator[None]:
    exceptions.set_strict_errors()
    try:
        yield
    finally:
        exceptions.set_strict_errors(False)


@pytest.mark.parametrize(
    "error",
    [
        exceptions.ConnectionFailure,
        exceptions.UnauthorizedError,
        exceptions.ChannelTimeoutError,
        exceptions.ResponseError,
        exceptions.ArtError,
        exceptions.ArtNotSupportedError,
        exceptions.ThumbnailUnavailableError,
        exceptions.HttpApiError,
        exceptions.MessageError,
        exceptions.TimeoutError,
        exceptions.ArtTimeoutError,
        exceptions.ArtUnavailableError,
        exceptions.ArtRequestTimeoutError,
        exceptions.ArtServiceUnavailableError,
    ],
)
def test_every_error_is_a_samsungtv_error(error: type) -> None:
    assert issubclass(error, exceptions.SamsungTVError)


def test_timeout_error_no_longer_hides_the_builtin_name() -> None:
    assert exceptions.TimeoutError is exceptions.SamsungTVTimeoutError
    assert exceptions.SamsungTVTimeoutError.__name__ == "SamsungTVTimeoutError"


def test_legacy_errors_are_still_assertion_errors() -> None:
    assert not exceptions.strict_errors()
    timeout = exceptions.art_timeout_error("no answer")
    unavailable = exceptions.art_unavailable_error("paused")
    assert type(timeout) is exceptions.ArtRequestTimeoutError
    assert type(unavailable) is exceptions.ArtServiceUnavailableError
    for error in (timeout, unavailable):
        assert isinstance(error, AssertionError)
        assert isinstance(error, exceptions.ArtTimeoutError)
    assert isinstance(unavailable, exceptions.ArtUnavailableError)
    assert isinstance(unavailable, exceptions.ArtRequestTimeoutError)


def test_strict_errors_are_not_assertion_errors(strict: None) -> None:
    timeout = exceptions.art_timeout_error("no answer")
    unavailable = exceptions.art_unavailable_error("paused")
    assert type(timeout) is exceptions.ArtTimeoutError
    assert type(unavailable) is exceptions.ArtUnavailableError
    assert not isinstance(timeout, AssertionError)
    assert not isinstance(unavailable, AssertionError)
    assert isinstance(unavailable, exceptions.ArtTimeoutError)


def test_sync_no_answer_strict(strict: None) -> None:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    tv.send_command = Mock()
    tv.wait_for_response = Mock(return_value={})
    with pytest.raises(exceptions.ArtTimeoutError, match="get_device_info") as raised:
        tv.get_device_info()
    assert not isinstance(raised.value, AssertionError)


@pytest.mark.asyncio
async def test_async_breaker_strict(strict: None) -> None:
    with patch.object(SamsungTVAsyncArt, "get_token"):
        tv = SamsungTVAsyncArt("127.0.0.1")
    tv.start_listening = AsyncMock()
    tv.send_command = AsyncMock()
    tv.close = AsyncMock()
    tv.wait_for_response = AsyncMock(return_value=None)
    with pytest.raises(exceptions.ArtTimeoutError) as raised:
        await tv.get_current()
    assert not isinstance(raised.value, AssertionError)
    for _ in range(async_art.ART_FAILURE_THRESHOLD - 1):   # get_current() was the first
        assert await tv._send_art_request({"request": "get_artmode_status"}) is None
    with pytest.raises(exceptions.ArtUnavailableError) as unavailable:
        await tv.get_artmode()
    assert not isinstance(unavailable.value, AssertionError)
