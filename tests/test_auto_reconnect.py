"""auto_reconnect: the listener comes back by itself after the TV drops the connection."""

import asyncio
import contextlib
from typing import Any, Awaitable, Callable, List
from unittest.mock import AsyncMock, Mock, patch

import pytest
from websockets.exceptions import ConnectionClosedError
from websockets.protocol import State

from samsungframetv import async_connection
from samsungframetv.async_art import SamsungTVAsyncArt
from samsungframetv.async_connection import CONNECTED, DISCONNECTED
from samsungframetv.async_remote import SamsungTVWSAsyncRemote

from .const import MS_CHANNEL_CONNECT_SAMPLE, MS_ERROR_SAMPLE


async def never_answer() -> str:
    await asyncio.Event().wait()
    return ""


def tv_messages(*items: Any) -> Callable[[], Awaitable[str]]:
    """recv() that gives items in turn (raising the exceptions), then waits forever"""
    queue = list(items)

    async def recv() -> str:
        if not queue:
            return await never_answer()
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    return recv


def remote(states: List[str]) -> SamsungTVWSAsyncRemote:
    tv = SamsungTVWSAsyncRemote("127.0.0.1", token="token")
    tv.auto_reconnect = True
    tv.connection_state_callback = states.append
    return tv


@pytest.mark.asyncio
async def test_listener_reconnects_and_keeps_the_callback(async_connection: Mock) -> None:
    async_connection.recv = AsyncMock(
        side_effect=tv_messages(
            MS_CHANNEL_CONNECT_SAMPLE, ConnectionClosedError(None, None), MS_CHANNEL_CONNECT_SAMPLE, MS_ERROR_SAMPLE
        )
    )
    async_connection.close = AsyncMock()
    # the closed connection is dead, the reopened one is alive
    async_connection.state = State.CLOSED
    states: List[str] = []
    got_event = asyncio.Event()
    tv = remote(states)

    def callback(event: str, response: Any) -> None:
        got_event.set()

    await tv.start_listening(callback)
    await asyncio.wait_for(got_event.wait(), 5)
    assert states == [CONNECTED, DISCONNECTED, CONNECTED]
    assert tv._recv_loop is not None
    tv._listening = False
    tv._recv_loop.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await tv._recv_loop


@pytest.mark.asyncio
async def test_off_by_default_listener_just_stops(async_connection: Mock) -> None:
    async_connection.recv = AsyncMock(side_effect=[MS_CHANNEL_CONNECT_SAMPLE, ConnectionClosedError(None, None)])
    states: List[str] = []
    tv = SamsungTVWSAsyncRemote("127.0.0.1", token="token")
    tv.connection_state_callback = states.append
    await tv.start_listening()
    await tv._recv_loop
    assert tv._reconnect_task is None
    assert states == [CONNECTED, DISCONNECTED]


@pytest.mark.asyncio
async def test_backoff_doubles_up_to_the_maximum() -> None:
    tv = remote([])
    tv._listening = True
    attempts = 0

    async def failing_open() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 8:
            tv._listening = False   # as close() would
        raise OSError("TV off")

    tv.open = failing_open  # type: ignore[method-assign]
    sleep = AsyncMock()
    with patch("samsungframetv.async_connection.asyncio.sleep", new=sleep), patch(
        "samsungframetv.async_connection.random.uniform", return_value=1
    ):
        await tv._auto_reconnect(None)
    delays = [c.args[0] for c in sleep.await_args_list]
    assert delays[:3] == [2, 4, 8]
    assert max(delays) == async_connection.RECONNECT_DELAY_MAX
    assert tv._reconnect_task is None


@pytest.mark.asyncio
async def test_close_stops_reconnecting() -> None:
    tv = remote([])
    tv._listening = True
    tv.open = AsyncMock(side_effect=OSError("TV off"))  # type: ignore[method-assign]
    waiting = asyncio.Event()

    async def long_sleep(delay: float) -> None:
        waiting.set()
        await never_answer()

    with patch("samsungframetv.async_connection.asyncio.sleep", new=long_sleep):
        tv._reconnect_task = asyncio.ensure_future(tv._auto_reconnect(None))
        await asyncio.wait_for(waiting.wait(), 5)
        await asyncio.wait_for(tv.close(), 5)
    assert tv._reconnect_task is None
    tv.open.assert_not_awaited()


@pytest.mark.asyncio
async def test_close_does_not_trigger_reconnect(async_connection: Mock) -> None:
    async_connection.recv = AsyncMock(side_effect=tv_messages(MS_CHANNEL_CONNECT_SAMPLE))

    async def close() -> None:
        async_connection.recv.side_effect = ConnectionClosedError(None, None)

    async_connection.close = AsyncMock(side_effect=close)
    states: List[str] = []
    tv = remote(states)
    await tv.start_listening()
    await tv.close()
    assert tv._reconnect_task is None
    assert states == [CONNECTED]


@pytest.mark.asyncio
async def test_failing_state_callback_is_logged_not_raised(async_connection: Mock) -> None:
    async_connection.recv = AsyncMock(side_effect=tv_messages(MS_CHANNEL_CONNECT_SAMPLE))
    async_connection.close = AsyncMock()
    tv = SamsungTVWSAsyncRemote("127.0.0.1", token="token")
    tv.connection_state_callback = Mock(side_effect=ValueError("bad callback"))
    assert await tv.start_listening() is True
    tv.connection_state_callback.assert_called_once_with(CONNECTED)
    tv._listening = False
    tv._recv_loop.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await tv._recv_loop


@pytest.mark.asyncio
async def test_art_refreshes_art_mode_after_reconnect() -> None:
    with patch.object(SamsungTVAsyncArt, "get_token"):
        tv = SamsungTVAsyncArt("127.0.0.1")
    tv.get_artmode = AsyncMock(side_effect=OSError("no answer"))  # type: ignore[method-assign]
    await tv._reconnected()
    tv.get_artmode.assert_awaited_once()
