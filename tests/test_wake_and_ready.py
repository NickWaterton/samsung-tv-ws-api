"""Fixes from the live watch test on a 2021 Frame (2026-12-10)."""

import json
from unittest.mock import AsyncMock, Mock, patch

import pytest

from samsungframetv import ipcontrol
from samsungframetv.art import SamsungTVArt
from samsungframetv.async_art import SamsungTVAsyncArt
from samsungframetv.ipcontrol import POWER_ART, POWER_STANDBY, POWER_TV, SamsungTVAsyncIPControl, SamsungTVIPControl

from .const import MS_CHANNEL_CONNECT_SAMPLE, MS_CHANNEL_READY_SAMPLE
from .test_art_api_6 import art_tv
from .test_ipcontrol import rest

CLIENT_CONNECT = json.dumps({"event": "ms.channel.clientConnect", "data": {"isHost": True, "attributes": {"name": "Smart Device"}}})


def refusing_ipc(cls=SamsungTVAsyncIPControl):
    ipc = cls("127.0.0.1", token="token")
    ipc.get_power = Mock(side_effect=ipcontrol.IPControlRefusedError("refused"))  # type: ignore[method-assign]
    return ipc


def test_read_power_state_says_when_it_guessed() -> None:
    assert refusing_ipc(SamsungTVIPControl).read_power_state() == (POWER_STANDBY, True)
    ipc = SamsungTVIPControl("127.0.0.1", token="token")
    ipc.get_power = Mock(return_value="powerOff")  # type: ignore[method-assign]
    assert ipc.read_power_state() == (POWER_STANDBY, False)
    assert ipc.get_power_state() == POWER_STANDBY


@pytest.mark.asyncio
async def test_refused_ip_control_after_wake_does_not_hide_art_mode() -> None:
    """the 2021 refuses IP Control for up to a minute after waking, REST and the art channel already know"""
    tv = art_tv(rest("on"), "on")
    assert await tv.get_power_state(refusing_ipc()) == POWER_ART
    tv = art_tv(rest("on"), "off")
    assert await tv.get_power_state(refusing_ipc()) == POWER_TV


@pytest.mark.asyncio
async def test_refused_ip_control_in_standby_is_still_standby() -> None:
    tv = art_tv(rest("standby"), "on")
    assert await tv.get_power_state(refusing_ipc()) == POWER_STANDBY
    tv.get_artmode.assert_not_awaited()


@pytest.mark.asyncio
async def test_ip_control_answering_power_off_still_wins() -> None:
    """a 2022 answers powerOff in standby: that is not a guess"""
    tv = art_tv(rest("on"), "on")
    ipc = SamsungTVAsyncIPControl("127.0.0.1", token="token")
    ipc.get_power = Mock(return_value="powerOff")  # type: ignore[method-assign]
    assert await tv.get_power_state(ipc) == POWER_STANDBY


def test_sync_refused_ip_control_after_wake() -> None:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    tv._get_rest_api = Mock(return_value=Mock(rest_device_info=Mock(return_value=rest("on"))))  # type: ignore[method-assign]
    tv._try_get_artmode = Mock(return_value="on")  # type: ignore[method-assign]
    assert tv.get_power_state(refusing_ipc(SamsungTVIPControl)) == POWER_ART


@pytest.mark.asyncio
async def test_async_open_skips_other_app_joining_before_ready() -> None:
    connection = Mock()
    connection.recv = AsyncMock(side_effect=[MS_CHANNEL_CONNECT_SAMPLE, CLIENT_CONNECT, MS_CHANNEL_READY_SAMPLE])
    connection.close = AsyncMock()
    with patch.object(SamsungTVAsyncArt, "get_token"):
        tv = SamsungTVAsyncArt("127.0.0.1", token="token")
    with patch("samsungframetv.async_connection.connect", new=AsyncMock(return_value=connection)):
        assert await tv.open() is connection
    connection.close.assert_not_awaited()


def test_sync_open_skips_other_app_joining_before_ready(connection: Mock) -> None:
    connection.recv.side_effect = [MS_CHANNEL_CONNECT_SAMPLE, CLIENT_CONNECT, MS_CHANNEL_READY_SAMPLE]
    tv = SamsungTVArt("127.0.0.1", token="token")
    assert tv.open() is connection
