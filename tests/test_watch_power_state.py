"""watch_power_state() reports power state changes, polling for TV's that send no standby or wake events."""

import asyncio
import json
from typing import Any, List, Optional, Tuple
from unittest.mock import AsyncMock, patch

import pytest

from samsungframetv import async_art
from samsungframetv.async_art import SamsungTVAsyncArt


def art_tv() -> SamsungTVAsyncArt:
    with patch.object(SamsungTVAsyncArt, "get_token"):
        return SamsungTVAsyncArt("127.0.0.1")


def readings(tv: SamsungTVAsyncArt, states: List[str]) -> asyncio.Event:
    """get_power_state() gives these in turn, then the last one forever. The event is set when they run out"""
    done = asyncio.Event()
    queue = list(states)

    async def get_power_state(ip_control: Any = None) -> str:
        if len(queue) == 1:
            done.set()
            return queue[0]
        return queue.pop(0)

    tv.get_power_state = get_power_state  # type: ignore[method-assign]
    return done


@pytest.fixture(autouse=True)
def fast_polling():
    with patch.object(async_art, "WATCH_FAST_INTERVAL", 0.001), patch.object(
        async_art, "WATCH_SLOW_INTERVAL", 0.001
    ):
        yield


async def watch(states: List[str], confirm: int = 2) -> List[Tuple[str, Optional[str]]]:
    tv = art_tv()
    reported: List[Tuple[str, Optional[str]]] = []
    done = readings(tv, states)
    tv.watch_power_state(lambda new, old: reported.append((new, old)), confirm=confirm)
    await asyncio.wait_for(done.wait(), 5)
    for _ in range(3):   # let the last reading be handled
        await asyncio.wait_for(asyncio.shield(asyncio.ensure_future(asyncio.sleep(0.01))), 5)
    tv.stop_watching()
    return reported


@pytest.mark.asyncio
async def test_first_state_then_confirmed_changes() -> None:
    reported = await watch(["art", "art", "standby", "standby", "standby"])
    assert reported == [("art", None), ("standby", "art")]


@pytest.mark.asyncio
async def test_single_reading_blip_is_not_reported() -> None:
    """eg 'on' (art mode unknown) for one check while the TV wakes"""
    reported = await watch(["standby", "on", "standby", "tv", "tv", "tv"])
    assert reported == [("standby", None), ("tv", "standby")]


@pytest.mark.asyncio
async def test_confirm_one_reports_every_change() -> None:
    reported = await watch(["art", "tv", "art", "art"], confirm=1)
    assert reported == [("art", None), ("tv", "art"), ("art", "tv")]


@pytest.mark.asyncio
async def test_slow_check_is_skipped_not_off() -> None:
    """a check that takes too long is no answer, it used to be reported as off (seen live on a 2021 Frame)"""
    tv = art_tv()
    reported: List[Tuple[str, Optional[str]]] = []
    calls = 0
    done = asyncio.Event()

    async def get_power_state(ip_control: Any = None) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            return "standby"
        if calls < 4:
            await asyncio.Event().wait()   # too slow
        done.set()
        return "standby"

    tv.get_power_state = get_power_state  # type: ignore[method-assign]
    with patch.object(async_art, "WATCH_CHECK_TIMEOUT", 0.01):
        tv.watch_power_state(lambda new, old: reported.append((new, old)))
        await asyncio.wait_for(done.wait(), 5)
    tv.stop_watching()
    assert reported == [("standby", None)]


@pytest.mark.asyncio
async def test_failing_callback_keeps_watching() -> None:
    tv = art_tv()
    calls: List[str] = []
    done = readings(tv, ["art", "tv", "tv", "tv"])

    def callback(new: str, old: Optional[str]) -> None:
        calls.append(new)
        raise ValueError("bad callback")

    tv.watch_power_state(callback)
    await asyncio.wait_for(done.wait(), 5)
    tv.stop_watching()
    assert calls == ["art", "tv"]


@pytest.mark.asyncio
async def test_async_callback() -> None:
    tv = art_tv()
    got = asyncio.Event()
    readings(tv, ["art"])

    async def callback(new: str, old: Optional[str]) -> None:
        got.set()

    tv.watch_power_state(callback)
    await asyncio.wait_for(got.wait(), 5)
    tv.stop_watching()


@pytest.mark.asyncio
async def test_art_event_triggers_a_check_straight_away() -> None:
    tv = art_tv()
    checks = 0
    second = asyncio.Event()

    async def get_power_state(ip_control: Any = None) -> str:
        nonlocal checks
        checks += 1
        if checks == 2:
            second.set()
        return "art"

    tv.get_power_state = get_power_state  # type: ignore[method-assign]
    with patch.object(async_art, "WATCH_FAST_INTERVAL", 1000), patch.object(async_art, "WATCH_SLOW_INTERVAL", 1000):
        tv.watch_power_state(lambda new, old: None)
        for _ in range(20):
            if checks:
                break
            await asyncio.wait_for(asyncio.shield(asyncio.ensure_future(asyncio.sleep(0.01))), 5)
        await tv.process_event(
            "d2d_service_message", {"data": json.dumps({"event": "art_mode_changed", "status": "off"})}
        )
        await asyncio.wait_for(second.wait(), 5)
    tv.stop_watching()


@pytest.mark.asyncio
async def test_close_stops_watching_but_the_circuit_breaker_does_not() -> None:
    tv = art_tv()
    readings(tv, ["art"])
    tv.watch_power_state(lambda new, old: None)
    task = tv._watch_task
    with patch("samsungframetv.async_connection.SamsungTVWSAsyncConnection.close", new=AsyncMock()):
        for _ in range(async_art.ART_FAILURE_THRESHOLD):
            await tv._art_request_timed_out("get_artmode_status")
        assert tv._watch_task is task and not task.done()
        await tv.close()
    assert tv._watch_task is None
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_stop_watching_from_the_callback() -> None:
    tv = art_tv()
    readings(tv, ["art"])
    tv.watch_power_state(lambda new, old: tv.stop_watching())
    task = tv._watch_task
    await asyncio.wait_for(task, 5)
    assert tv.power_state == "art"


async def event_then_one_check(
    event: dict, new_state: str, ip_control: Any = None, trust_events: bool = True, start: str = "art"
) -> List[Tuple[str, Optional[str]]]:
    """Watch with slow polling: first state start, then an art event and exactly one more check giving new_state"""
    tv = art_tv()
    reported: List[Tuple[str, Optional[str]]] = []
    state = start
    checks = 0
    checked = [asyncio.Event(), asyncio.Event()]

    async def get_power_state(ip_control: Any = None) -> str:
        nonlocal checks
        checks += 1
        checked[min(checks, 2) - 1].set()
        return state

    tv.get_power_state = get_power_state  # type: ignore[method-assign]
    tv.get_artmode = AsyncMock(return_value="off")  # type: ignore[method-assign]   # asked on wakeup
    with patch.object(async_art, "WATCH_FAST_INTERVAL", 1000), patch.object(async_art, "WATCH_SLOW_INTERVAL", 1000):
        tv.watch_power_state(
            lambda new, old: reported.append((new, old)), ip_control=ip_control, trust_events=trust_events
        )
        await asyncio.wait_for(checked[0].wait(), 5)
        state = new_state
        await tv.process_event("d2d_service_message", {"data": json.dumps(event)})
        await asyncio.wait_for(checked[1].wait(), 5)
        for _ in range(3):   # let the check be handled
            await asyncio.wait_for(asyncio.shield(asyncio.ensure_future(asyncio.sleep(0.01))), 5)
    tv.stop_watching()
    return reported


@pytest.mark.asyncio
async def test_standby_event_agreeing_with_the_check_is_reported_at_once() -> None:
    reported = await event_then_one_check({"event": "go_to_standby"}, "standby")
    assert reported == [("art", None), ("standby", "art")]


@pytest.mark.asyncio
async def test_art_on_event_agreeing_with_the_check_is_reported_at_once() -> None:
    reported = await event_then_one_check({"event": "art_mode_changed", "status": "on"}, "art", start="tv")
    assert reported == [("tv", None), ("art", "tv")]
    reported = await event_then_one_check({"event": "art_mode_changed", "status": "off"}, "tv")
    assert reported == [("art", None)]   # art off also comes on the way to standby on 6.0: confirm it
    reported = await event_then_one_check({"event": "go_to_standby"}, "tv")
    assert reported == [("art", None)]   # disagrees: confirm it


@pytest.mark.asyncio
async def test_wakeup_is_only_trusted_with_ip_control() -> None:
    reported = await event_then_one_check({"event": "wakeup"}, "tv")
    assert reported == [("art", None)]
    reported = await event_then_one_check({"event": "wakeup"}, "tv", ip_control=object())
    assert reported == [("art", None), ("tv", "art")]


@pytest.mark.asyncio
async def test_trust_events_off_waits_for_confirm() -> None:
    reported = await event_then_one_check({"event": "go_to_standby"}, "standby", trust_events=False)
    assert reported == [("art", None)]
