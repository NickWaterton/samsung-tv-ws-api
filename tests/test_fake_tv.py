"""
The async art client against a fake TV over real sockets (tests/faketv.py), replaying diagnose
reports recorded on a 2021 Frame (art API 2.03) and a 2022 Frame (4.3.4.0).

These cover what method-level mocks can't: the wire format, connect and ready events, reconnects,
events arriving while a request is pending, and the content-sharing sockets.
"""

import asyncio
from typing import AsyncIterator, List, Optional, Tuple

import pytest
import pytest_asyncio

from samsungframetv import exceptions
from samsungframetv.art import SamsungTVArt
from samsungframetv.async_art import SamsungTVAsyncArt

from .faketv import FakeTV

REPORT_2021 = "2021_frame_QN55LS03A.json"
REPORT_2022 = "2022_frame_QN43LS03B.json"


async def until(condition, timeout: float = 5) -> None:  # type: ignore[no-untyped-def]
    """wait until condition() is true (asyncio.sleep is patched out in tests, so wait on an Event)"""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not condition():
        assert loop.time() < end, "timed out waiting"
        try:
            await asyncio.wait_for(asyncio.Event().wait(), 0.01)
        except asyncio.TimeoutError:
            pass


@pytest_asyncio.fixture
async def tv_2021() -> AsyncIterator[FakeTV]:
    async with FakeTV(REPORT_2021) as tv:
        yield tv


@pytest_asyncio.fixture
async def tv_2022() -> AsyncIterator[FakeTV]:
    async with FakeTV(REPORT_2022) as tv:
        yield tv


def client(tv: FakeTV) -> SamsungTVAsyncArt:
    return SamsungTVAsyncArt("127.0.0.1", port=tv.port, token="12345678", timeout=5)


@pytest.mark.asyncio
async def test_2021_replay(tv_2021: FakeTV) -> None:
    art = client(tv_2021)
    try:
        assert await art.get_api_version() == "2.03"     # api_version got -9, then get_api_version
        assert [r["request"] for r in tv_2021.received][-2:] == ["api_version", "get_api_version"]
        assert await art.get_artmode() == "on"
        current = await art.get_current()
        assert current["content_id"] == "MY_F0020"
        caps = await art.get_capabilities()
        assert caps.tier == "2.03" and caps.sends_power_events and caps.myshelf
        assert (await art.get_artmode_settings("brightness"))["value"] == "0"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_2022_replay(tv_2022: FakeTV) -> None:
    art = client(tv_2022)
    try:
        assert await art.get_api_version() == "4.3.4.0"
        assert "get_api_version" not in [r["request"] for r in tv_2022.received]
        assert await art.get_artmode() == "on"
        assert (await art.get_current())["content_id"] == "SAM-S0397"
        types, colours = await art.get_matte_list(include_colour=True)
        assert {"matte_type": "modernthin"} in types and colours
        assert await art.get_power_state() == "art"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_unknown_request_2021_answers_not_supported(tv_2021: FakeTV) -> None:
    art = client(tv_2021)
    art.check_capabilities = False   # send it, to see what the TV does
    try:
        with pytest.raises(exceptions.ArtNotSupportedError) as raised:
            await art._send_art_request({"request": "get_art_picture_mode"})
        assert raised.value.request == "get_art_picture_mode"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_unknown_request_2022_is_ignored(tv_2022: FakeTV) -> None:
    art = client(tv_2022)
    try:
        await art.get_api_version()
        # the capability table stops it before it is sent
        with pytest.raises(exceptions.ArtNotSupportedError):
            await art._send_art_request({"request": "get_brightness_sensor_setting"})
        sent = len(tv_2022.received)
        art.check_capabilities = False
        assert await art._send_art_request({"request": "get_motion_timer"}, timeout=0.2) is None
        assert tv_2022.received[sent]["request"] == "get_motion_timer"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_client_connect_before_ready_is_skipped(tv_2021: FakeTV) -> None:
    tv_2021.before_ready = [{"event": "ms.channel.clientConnect", "data": {}}]
    art = client(tv_2021)
    try:
        assert await art.get_artmode() == "on"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_events_update_art_mode(tv_2021: FakeTV) -> None:
    art = client(tv_2021)
    try:
        assert await art.start_listening()
        assert art.art_mode is True
        await tv_2021.push({"event": "art_mode_changed", "status": "off"})
        await until(lambda: art.art_mode is False)
        await tv_2021.push({"event": "art_mode_changed", "status": "on"})
        await until(lambda: art.art_mode is True)
        await tv_2021.push({"event": "go_to_standby"})
        await until(lambda: art.art_mode is False)
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_set_artmode_round_trip(tv_2022: FakeTV) -> None:
    art = client(tv_2022)
    try:
        assert await art.set_artmode("off") is True
        assert tv_2022.art_mode == "off"
        assert await art.get_artmode() == "off"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_auto_reconnect_after_the_tv_drops(tv_2021: FakeTV) -> None:
    states: List[str] = []
    art = client(tv_2021)
    art.auto_reconnect = True
    art.connection_state_callback = states.append
    try:
        assert await art.start_listening()
        await until(lambda: len(tv_2021.connections) == 1)
        tv_2021.refuse = True
        tv_2021.drop()
        await until(lambda: "disconnected" in states)
        refused_attempts = len(tv_2021.received)
        tv_2021.refuse = False
        await until(lambda: states[-1:] == ["connected"])
        # the art mode is asked for again after the reconnect
        await until(lambda: len(tv_2021.received) > refused_attempts)
        assert tv_2021.received[-1]["request"] == "get_artmode_status"
        assert await art.get_artmode() == "on"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_request_while_dropped_reconnects_on_next_send(tv_2022: FakeTV) -> None:
    art = client(tv_2022)
    try:
        assert await art.get_artmode() == "on"
        tv_2022.drop_on = {"get_current_artwork"}
        assert await art._send_art_request({"request": "get_current_artwork"}, timeout=0.5) is None
        tv_2022.drop_on = set()
        assert (await art.get_current())["content_id"] == "SAM-S0397"
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_thumbnail_list_over_the_transfer_socket(tv_2022: FakeTV) -> None:
    tv_2022.thumbnails = [("SAM-S0397", b"\xff\xd8one"), ("MY_F0001", b"\xff\xd8two")]
    art = client(tv_2022)
    try:
        thumbnails = await art.get_thumbnail_list(["SAM-S0397", "MY_F0001"])
        assert thumbnails == {"SAM-S0397.jpg": b"\xff\xd8one", "MY_F0001.jpg": b"\xff\xd8two"}
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_thumbnail_socket_closed_part_way(tv_2022: FakeTV) -> None:
    tv_2022.thumbnails = [("SAM-S0397", b"\xff\xd8" + bytes(1000))]
    tv_2022.thumbnail_cut_after = 200
    art = client(tv_2022)
    try:
        with pytest.raises(asyncio.IncompleteReadError):
            await art.get_thumbnail_list(["SAM-S0397"])
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_thumbnail_none_sent(tv_2021: FakeTV) -> None:
    """the 2021 closes the socket without sending anything for many Art Store items"""
    tv_2021.thumbnails = []
    art = client(tv_2021)
    try:
        with pytest.raises(exceptions.ThumbnailUnavailableError):
            await art.get_thumbnail("SAM-S2753")
    finally:
        await art.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("report", [REPORT_2021, REPORT_2022])
async def test_upload(report: str) -> None:
    async with FakeTV(report) as tv:
        art = client(tv)
        try:
            image = b"\xff\xd8" + bytes(200_000)
            assert await art.upload(image, file_type="jpg") == "MY_F0001"
            assert tv.uploads == [image]
            assert await art.upload(image, file_type="jpg") == "MY_F0002"
        finally:
            await art.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("report", [REPORT_2021, REPORT_2022])
@pytest.mark.parametrize("image", [b"", b"\xff\xd8" + bytes(30)], ids=["empty", "exact-2x-chunk"])
async def test_upload_wire_framing_and_omit_portrait_matte(report: str, image: bytes) -> None:
    """Validate D2D wire framing and portrait_matte_id omission over FakeTV sockets.

    FakeTV reads via readexactly(fileLength), so TCP coalescing hides empty write(b"")
    calls; zero-empty-chunk behavior is enforced directly in tests/test_art.py.
    """
    async with FakeTV(report) as tv:
        art = client(tv)
        try:
            assert (
                await art.upload(
                    image,
                    file_type="jpg",
                    matte="modern_warm",
                    portrait_matte=None,
                    CHUNK_SIZE=16,
                )
                == "MY_F0001"
            )
            assert tv.uploads == [image]
            send_requests = [r for r in tv.received if r.get("request") == "send_image"]
            assert len(send_requests) == 1
            req = send_requests[0]
            assert req["matte_id"] == "modern_warm"
            assert req["file_size"] == len(image)
            assert "portrait_matte_id" not in req
        finally:
            await art.close()


@pytest.mark.asyncio
async def test_watch_power_state_sees_standby_event(tv_2021: FakeTV) -> None:
    reported: List[Tuple[str, Optional[str]]] = []
    art = client(tv_2021)
    try:
        art.watch_power_state(lambda new, old: reported.append((new, old)), confirm=1)
        await until(lambda: reported == [("art", None)])
        tv_2021.rest["device"]["PowerState"] = "standby"
        await tv_2021.push({"event": "go_to_standby"})
        await until(lambda: reported[-1:] == [("standby", "art")])
    finally:
        await art.close()


def sync_client(tv: FakeTV) -> SamsungTVArt:
    return SamsungTVArt("127.0.0.1", port=tv.port, token="12345678", timeout=5)


@pytest.mark.asyncio
@pytest.mark.parametrize("report,version", [(REPORT_2021, "2.03"), (REPORT_2022, "4.3.4.0")])
async def test_sync_client_replay(report: str, version: str) -> None:
    """the sync client blocks, so it runs in a thread while the fake TV runs in the event loop"""
    async with FakeTV(report) as tv:
        art = sync_client(tv)

        def run() -> Tuple[str, str, dict]:
            try:
                return art.get_api_version(), art.get_artmode(), art.get_current()
            finally:
                art.close()

        api_version, artmode, current = await asyncio.to_thread(run)
        assert (api_version, artmode) == (version, "on")
        assert current["content_id"]


@pytest.mark.asyncio
async def test_sync_thumbnail_list(tv_2022: FakeTV) -> None:
    tv_2022.thumbnails = [("SAM-S0397", b"\xff\xd8one")]
    art = sync_client(tv_2022)

    def run() -> dict:
        try:
            return art.get_thumbnail_list(["SAM-S0397"])
        finally:
            art.close()

    assert await asyncio.to_thread(run) == {"SAM-S0397.jpg": bytearray(b"\xff\xd8one")}


@pytest.mark.asyncio
async def test_2021_thumbnail_list_is_fetched_one_by_one(tv_2021: FakeTV) -> None:
    """art API 2.03 fails every get_thumbnail_list (error -1), so the library uses get_thumbnail"""
    tv_2021.thumbnails = [("MY_F0020", b"\xff\xd8one")]
    art = client(tv_2021)
    try:
        assert await art.get_thumbnail_list(["MY_F0020"]) == {"MY_F0020.jpg": b"\xff\xd8one"}
        sent = [r["request"] for r in tv_2021.received]
        assert "get_thumbnail" in sent and "get_thumbnail_list" not in sent
    finally:
        await art.close()


@pytest.mark.asyncio
async def test_2021_sync_thumbnail_list_is_fetched_one_by_one(tv_2021: FakeTV) -> None:
    tv_2021.thumbnails = [("MY_F0020", b"\xff\xd8one")]
    art = sync_client(tv_2021)

    def run() -> dict:
        try:
            return art.get_thumbnail_list(["MY_F0020"])
        finally:
            art.close()

    assert await asyncio.to_thread(run) == {"MY_F0020.jpg": bytearray(b"\xff\xd8one")}
    assert "get_thumbnail_list" not in [r["request"] for r in tv_2021.received]
