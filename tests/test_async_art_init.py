"""SamsungTVAsyncArt must not block the event loop: no network calls in the constructor."""

from typing import Any, Dict
from unittest.mock import AsyncMock, patch

import pytest

from samsungframetv.async_art import SamsungTVAsyncArt


def rest_info(model: str) -> Dict[str, Any]:
    return {"device": {"model": model}}


@pytest.mark.asyncio
async def test_constructor_makes_no_network_calls() -> None:
    with patch("samsungframetv.async_art.SamsungTVWS") as sync_tv, patch(
        "samsungframetv.rest.requests.get"
    ) as get:
        SamsungTVAsyncArt("127.0.0.1", port=8002)
    sync_tv.assert_not_called()
    get.assert_not_called()


@pytest.mark.asyncio
async def test_open_pairs_once_on_2024_tv_without_token() -> None:
    tv = SamsungTVAsyncArt("127.0.0.1", port=8002)
    tv._get_device_info = AsyncMock(return_value=rest_info("24_PONTUSM_FTV"))
    tv.pair = AsyncMock(return_value="new")
    await tv._get_token_if_needed()
    await tv._get_token_if_needed()
    tv.pair.assert_awaited_once()
    tv._get_device_info.assert_awaited_once()


@pytest.mark.asyncio
async def test_open_does_not_pair_older_tv() -> None:
    tv = SamsungTVAsyncArt("127.0.0.1", port=8002)
    tv._get_device_info = AsyncMock(return_value=rest_info("22_PONTUSM_FTV"))
    tv.pair = AsyncMock()
    await tv._get_token_if_needed()
    tv.pair.assert_not_awaited()


@pytest.mark.asyncio
async def test_open_skips_check_when_there_is_a_token() -> None:
    tv = SamsungTVAsyncArt("127.0.0.1", port=8002, token="token")
    tv._get_device_info = AsyncMock()
    tv.pair = AsyncMock()
    await tv._get_token_if_needed()
    tv._get_device_info.assert_not_awaited()
    tv.pair.assert_not_awaited()


@pytest.mark.asyncio
async def test_pairing_failure_does_not_stop_open() -> None:
    tv = SamsungTVAsyncArt("127.0.0.1", port=8002)
    tv._get_device_info = AsyncMock(return_value=rest_info("25_PONTUSM_FTV"))
    tv.pair = AsyncMock(side_effect=OSError("refused"))
    await tv._get_token_if_needed()
    tv.pair.assert_awaited_once()


@pytest.mark.asyncio
async def test_open_checks_token_before_connecting() -> None:
    tv = SamsungTVAsyncArt("127.0.0.1", port=8002)
    calls = []

    async def connect(*args: Any) -> None:
        calls.append("open")
        raise OSError("refused")

    tv._get_token_if_needed = AsyncMock(side_effect=lambda: calls.append("token"))
    with patch("samsungframetv.async_connection.SamsungTVWSAsyncConnection.open", new=connect):
        with pytest.raises(OSError):
            await tv.open()
    assert calls == ["token", "open"]
