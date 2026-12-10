"""
SamsungTVWS - Samsung Smart TV WS API wrapper

Copyright (C) 2019 DSR! <xchwarze@gmail.com>
Copyright (C) 2021 Matthew Garrett <mjg59@srcf.ucam.org>
Copyright (C) 2024,2025 Nick Waterton <n.waterton@outlook.com>

SPDX-License-Identifier: LGPL-3.0
"""

import contextlib
from datetime import datetime
import json
import logging
import random
from pathlib import Path
import asyncio
import time
import aiohttp
from typing import Any, Dict, List, Optional, Union, Callable, Awaitable, TypeVar
from urllib.parse import urlparse
import uuid

from . import capabilities, exceptions, helper
from .command import SamsungTVCommand
from .async_connection import SamsungTVWSAsyncConnection, DEFAULT_OPEN_TIMEOUT
from .remote import SamsungTVWS
from .event import D2D_SERVICE_MESSAGE_EVENT, IGNORE_EVENTS_BEFORE_READY, MS_CHANNEL_READY_EVENT
from .async_rest import SamsungTVAsyncRest
from .helper import get_ssl_context, is_true
from . import ipcontrol

_LOGGING = logging.getLogger(__name__)
_T = TypeVar("_T")

ART_ENDPOINT = "com.samsung.art-app"

# The art service can stop answering (seen on 2022 Frames after watching TV) while the
# websocket stays open. After this many timeouts in a row the connection is closed and
# requests fail fast for a cooldown period, which doubles each time the TV still does not answer.
ART_FAILURE_THRESHOLD = 3
ART_COOLDOWN_START = 30
ART_COOLDOWN_MAX = 240
# seconds to wait for a reply. A TV with another client on the art channel (eg openHAB or
# Home Assistant) can take more than 2s to answer content requests
ART_RESPONSE_TIMEOUT = 5
D2D_CLOSE_TIMEOUT = 2   # seconds to wait for a transfer socket to close
# an upload that timed out can still be added by the TV later. Its image_added is matched to it, not
# to the next upload, for this many seconds (issues #10 and #27)
UPLOAD_LATE_REPLY_WINDOW = 300
# watch_power_state(): seconds between checks just after a change (or an art event), and when nothing
# has changed for WATCH_FAST_PERIOD seconds. One check may take up to WATCH_CHECK_TIMEOUT
WATCH_FAST_INTERVAL = 2
WATCH_SLOW_INTERVAL = 30
WATCH_FAST_PERIOD = 60
WATCH_CHECK_TIMEOUT = 10
# art events that mean the power state may have changed
_AWAKE = "awake"   # wakeup event: on, but the mode is not known yet
_AWAKE_STATES = (ipcontrol.POWER_ON, ipcontrol.POWER_TV, ipcontrol.POWER_ART)
_POWER_HINT_EVENTS = ("art_mode_changed", "go_to_standby", "wakeup", "set_artmode_status")


class _UploadWaiter:
    """an upload waiting for the TV's image_added event"""

    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        self.future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.abandoned_at: Optional[float] = None


class ArtChannelEmitCommand(SamsungTVCommand):
    def __init__(self, params: Dict[str, Any]) -> None:
        super().__init__("ms.channel.emit", params)

    @staticmethod
    def art_app_request(data: Dict[str, Any]) -> "ArtChannelEmitCommand":
        return ArtChannelEmitCommand(
            {
                "event": "art_app_request",
                "to": "host",
                "data": json.dumps(data),
            }
        )


class SamsungTVAsyncArt(SamsungTVWSAsyncConnection):
    # fail at once on requests the TV's art API version does not have, see capabilities.py
    check_capabilities = True

    def __init__(
        self,
        host,
        token=None,
        token_file=None,
        port=8001,
        timeout=None,
        key_press_delay=1,
        name="SamsungTvRemote",
    ):
        super().__init__(
            host,
            endpoint=ART_ENDPOINT,
            token=token,
            token_file=token_file,
            port=port,
            timeout=timeout,
            key_press_delay=key_press_delay,
            name=name,
        )
        self.art_uuid = str(uuid.uuid4())
        self._rest_api: Optional[SamsungTVAsyncRest] = None
        self.art_mode = None
        self.session = None
        self.lock = asyncio.Lock()
        self.pending_requests = {}
        self.callbacks = {}
        self._art_timeouts = 0
        self._art_cooldown = 0
        self._art_unavailable_until = 0.0
        self._thumbnail_list_only = False   # 2022+ Frames only answer get_thumbnail_list
        self._slideshow_name: Optional[str] = None   # auto_rotation or slideshow, see _slideshow_request
        self._upload_waiters: List[_UploadWaiter] = []   # in upload order, see _match_image_added
        self._artmode_waiters: List[Any] = []   # (mode, future) for set_artmode
        self._power_hint: Optional[asyncio.Event] = None   # set by art events, see watch_power_state
        self._hinted_state: Optional[str] = None           # the state an art event says the TV is going to
        self._watch_task: Optional["asyncio.Task[None]"] = None
        self.power_state: Optional[str] = None   # last state watch_power_state reported
        self._token_checked = False     # see _get_token_if_needed

    def get_token(self):
        '''
        Open and close remote control websocket to get/check token.
        Blocking (sync REST and websocket calls), so not called from the constructor any more. open() now
        does the same check without blocking, use pair() to ask for a token yourself
        '''
        SamsungTVWS(self.host, port=self.port, token=self.token, token_file=self.token_file, timeout=self.timeout)

    async def _get_token_if_needed(self) -> None:
        """
        2024+ TV's only show the Allow prompt on the remote control channel, so without a token the art
        channel can't connect. Ask for one there first, once. This used to be done (blocking) in the constructor
        """
        if self._token_checked:
            return
        self._token_checked = True
        if self._get_token():
            return
        try:
            info = await asyncio.wait_for(self._get_device_info(), self.timeout or DEFAULT_OPEN_TIMEOUT)
        except asyncio.TimeoutError:
            return
        if ipcontrol.model_year(info) >= 24:
            try:
                await self.pair()
            except Exception as e:
                _LOGGING.debug("%s: could not get a token on the remote control channel: %r", self.host, e)

    async def open(self):
        await self._get_token_if_needed()
        await super().open()

        # Override base class to wait for MS_CHANNEL_READY_EVENT
        assert self.connection
        try:
            response = await asyncio.wait_for(self._wait_for_ready(self.connection), self.timeout or DEFAULT_OPEN_TIMEOUT)
        except asyncio.TimeoutError:
            await self.close()
            raise exceptions.ConnectionFailure("{} art channel did not send ms.channel.ready".format(self.host)) from None

        if response.get("event") != MS_CHANNEL_READY_EVENT:
            await self.close()
            raise exceptions.ConnectionFailure(response)

        return self.connection

    async def _wait_for_ready(self, connection) -> Dict[str, Any]:
        """the first message that is not another app joining or leaving, which should be ms.channel.ready"""
        while True:
            response = helper.process_api_response(await connection.recv())
            event = response.get("event", "*")
            self._websocket_event(event, response)
            if event not in IGNORE_EVENTS_BEFORE_READY:
                return response

    async def close(self):
        # we no longer hear art mode events, so the last state may go stale
        self.art_mode = None
        if not self._closing_internally:
            # the caller is done with us. Not when the circuit breaker or a reconnect drops the connection
            self.stop_watching()
        if self.session:
            await self.session.close()
        await super().close()
   
    async def start_listening(self) -> bool:  # type: ignore[override]
        # Override base class to process events
        if not self.is_alive():
            await self.open()
        if await super().start_listening(self.process_event):
            try:
                await self.get_artmode()
            except (exceptions.SamsungTVError, AssertionError):
                pass
            return True
        return False
            
    async def _reconnected(self) -> None:
        # art mode events may have been missed while the connection was down
        with contextlib.suppress(Exception):
            await self.get_artmode()

    def get_uuid(self):
        self.art_uuid = str(uuid.uuid4())
        return self.art_uuid
        
    async def wait_for_response(self, request_uuid, timeout=ART_RESPONSE_TIMEOUT):
        data = None
        try:
            if request_uuid not in self.pending_requests.keys():
                self.pending_requests[request_uuid] = asyncio.Future()
            response = await asyncio.wait_for(self.pending_requests[request_uuid], timeout)
            data = helper.parse_json_string(response["data"], {})
            if response.get("binary"):
                data["binary"] = response["binary"]    # older art API's send files inline
        except asyncio.exceptions.TimeoutError:
            pass
        self.pending_requests.pop(request_uuid, None)
        if data and data.get("event", "*") == "error":
            raise helper.art_error_from_reply(data)
        return data

    def _check_reply(self, data: Optional[_T]) -> _T:
        """raise an ArtTimeoutError when an art request got no answer (used to be a bare assert)"""
        if not data:
            raise exceptions.art_timeout_error(
                "{} did not answer the art request {}".format(self.host, getattr(self, "_last_art_request", None))
            )
        return data

    async def _send_art_request(
        self,
        request_data: Dict[str, Any],
        wait_for_event: Optional[str] = None,
        timeout: float = ART_RESPONSE_TIMEOUT,
        count_timeout: bool = True,
    ) -> Optional[Dict[str, Any]]:
        remaining = self._art_unavailable_until - time.monotonic()
        if remaining > 0:
            raise exceptions.art_unavailable_error(
                "{} art service is not answering, retry in {:.0f}s".format(self.host, remaining)
            )
        self._check_supported(request_data.get("request"))
        if not request_data.get("id"):
            request_data["id"] = self.get_uuid()            #old api
        request_data["request_id"] = request_data["id"]     #new api
        self.pending_requests[wait_for_event or request_data["id"]] = asyncio.Future()
        await self.start_listening()
        # after start_listening, which sends its own get_artmode on a new connection
        self._last_art_request = request_data.get("request")
        # no key press delay, the reply is what we wait for
        await self.send_command(ArtChannelEmitCommand.art_app_request(request_data), key_press_delay=0)
        data = await self.wait_for_response(wait_for_event or request_data["id"], timeout)
        if data is None:
            if count_timeout:
                await self._art_request_timed_out(request_data.get("request"))
        else:
            self._art_timeouts = self._art_cooldown = 0
        return data

    def _check_supported(self, request: Optional[str]) -> None:
        """
        raise ArtNotSupportedError, without sending, for a request this TV's art API version does not have.
        2022+ Frames don't answer those, so they would only time out. Set check_capabilities False to send anyway
        """
        version = getattr(self, "_api_version", None)
        if self.check_capabilities and not capabilities.request_supported(version, request):
            error = exceptions.art_error(exceptions.ArtErrorCode.NOT_SUPPORTED_API, request)
            error.args = ("{} has no {} request on art API {}, not sent".format(self.host, request, version),)
            raise error

    def reset_art_service(self) -> None:
        """forget past timeouts, eg when you know the TV has just been turned on"""
        self._art_timeouts = self._art_cooldown = 0
        self._art_unavailable_until = 0.0

    @property
    def art_service_available(self) -> bool:
        """False while requests are failing fast because the art service stopped answering"""
        return time.monotonic() >= self._art_unavailable_until

    async def _art_request_timed_out(self, request: Optional[str]) -> None:
        self._art_timeouts += 1
        # after a cooldown, one more timeout is enough to back off again
        threshold = 1 if self._art_cooldown else ART_FAILURE_THRESHOLD
        _LOGGING.debug("art request %s timed out (%d/%d)", request, self._art_timeouts, threshold)
        if self._art_timeouts < threshold:
            return
        self._art_timeouts = 0
        self._art_cooldown = min(self._art_cooldown * 2 or ART_COOLDOWN_START, ART_COOLDOWN_MAX)
        self._art_unavailable_until = time.monotonic() + self._art_cooldown
        _LOGGING.warning(
            "%s art service is not answering, closing the connection and pausing requests for %ds",
            self.host, self._art_cooldown,
        )
        self._closing_internally = True
        try:
            with contextlib.suppress(Exception):
                await self.close()
        finally:
            self._closing_internally = False
        
    async def process_event(self, event=None, response=None):
        if event == D2D_SERVICE_MESSAGE_EVENT:
            self._art_timeouts = 0      # the art service is answering
            data = helper.parse_json_string(response["data"], {})
            sub_event = data.get("event", "*")
            if 'artmode_status' in sub_event:
                # API 5.x may use 'status' instead of 'value'
                self.art_mode = data.get('value', data.get('status', 'off')) == 'on'
            elif sub_event == 'art_mode_changed':
                self.art_mode = data.get('status', 'off') == 'on'
            # not get_artmode_status, art API 6.0 says on in standby
            if sub_event in ('art_mode_changed', 'set_artmode_status', 'artmode_status'):
                self._art_mode_reported(data.get('value', data.get('status')))
            elif sub_event == 'go_to_standby':
                self.art_mode = False
            elif 'wakeup' in sub_event:
                asyncio.create_task(self.get_artmode())
                
            if self._power_hint is not None and any(e in sub_event for e in _POWER_HINT_EVENTS):
                self._hinted_state = self._state_from_event(sub_event, data)
                self._power_hint.set()

            if sub_event in self.callbacks.keys():
                awaitable = self.callbacks[sub_event](event, response)
                if awaitable:
                    asyncio.create_task(awaitable)
                
            request_id = data.get('request_id', data.get('id'))
            if sub_event == "image_added" and self._match_image_added(request_id, response):
                return
            try:
                if request_id in self.pending_requests.keys():
                    self.pending_requests[request_id].set_result(response)
                elif sub_event in self.pending_requests.keys():
                    self.pending_requests[sub_event].set_result(response)
            except asyncio.exceptions.InvalidStateError:    #already completed
                pass
                
    def _art_mode_reported(self, mode: Optional[str]) -> None:
        """tell set_artmode() waiting for this mode that the TV reported it"""
        for waiting_for, future in self._artmode_waiters:
            if waiting_for == mode and not future.done():
                future.set_result(True)

    def _match_image_added(self, request_id: Optional[str], response: Dict[str, Any]) -> bool:
        """
        give an image_added event to the upload it belongs to, True if it was used. The 2021 Frame (art
        API 2.03) sends the upload's id, the 2022 (4.3.4.0) sends none, so those go to the oldest upload,
        which is the one the TV finished first. Uploads that timed out stay in the list for a while, so
        their late event is not taken as the answer to the next upload
        """
        now = time.monotonic()
        self._upload_waiters = [
            w for w in self._upload_waiters if w.abandoned_at is None or now - w.abandoned_at < UPLOAD_LATE_REPLY_WINDOW
        ]
        if not self._upload_waiters:
            return False
        if request_id:
            waiter = next((w for w in self._upload_waiters if w.request_id == request_id), None)
            if waiter is None:
                _LOGGING.debug("image_added for an upload we are not waiting for: %s", request_id)
                return True
        else:
            waiter = self._upload_waiters[0]
        self._upload_waiters.remove(waiter)
        if waiter.abandoned_at is not None:
            _LOGGING.warning("%s added an upload %.0fs after it timed out: %s", self.host, now - waiter.abandoned_at,
                             helper.parse_json_string(response["data"], {}).get("content_id"))
        elif not waiter.future.done():
            waiter.future.set_result(response)
        return True

    async def _wait_for_image_added(self, waiter: _UploadWaiter, timeout: float) -> Optional[Dict[str, Any]]:
        try:
            response = await asyncio.wait_for(asyncio.shield(waiter.future), timeout)
        except asyncio.TimeoutError:
            waiter.abandoned_at = time.monotonic()
            _LOGGING.warning("%s did not confirm the upload within %ss, it may still be added", self.host, timeout)
            return None
        return helper.parse_json_string(response["data"], {})

    def set_callback(self, trigger, callback=None):
        if not callback:
            self.callbacks.pop(trigger, None)
        else:
            self.callbacks[trigger] = callback
            
    def get_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession()
            self._rest_api = None
        return self.session

    def _get_rest_api(self) -> SamsungTVAsyncRest:
        self.get_session()
        if self._rest_api is None:
            self._rest_api = SamsungTVAsyncRest(host=self.host, port=self.port, session=self.session)
        return self._rest_api
        
    async def _get_device_info(self):
        try:
            async with self.lock:
                await asyncio.sleep(0.1)    #do not hit rest api to frequently
                return await self._get_rest_api().rest_device_info()
        except Exception as e:
            pass
        return {}

    async def supported(self) -> bool:
        data = await self._get_device_info()
        if data.get("device", {}).get("FrameTVSupport") == "true":
            return True
        # some TV's with art mode (eg S95H) report FrameTVSupport false, so ask the art channel
        if data.get("device", {}).get("PowerState", "off") == "on":
            return await self._try_get_artmode() is not None
        return False

    async def _try_get_artmode(self, timeout=5) -> Optional[str]:
        """get_artmode(), returning None instead of raising if the art channel does not answer"""
        try:
            return await asyncio.wait_for(self.get_artmode(), timeout)
        except Exception as e:
            _LOGGING.debug("art channel did not answer: %s", e)
        return None

    async def get_power_state(self, ip_control: Optional[ipcontrol.SamsungTVAsyncIPControl] = None) -> str:
        """
        returns one of 'off', 'standby', 'tv', 'art' or 'on' (on, but art mode unknown)
        ip_control: optional paired SamsungTVAsyncIPControl, the most reliable source
        """
        ip_state = None
        refused = False
        if ip_control is not None:
            try:
                ip_state, refused = await ip_control.async_read_power_state()
                if ip_state != ipcontrol.POWER_OFF and not refused:
                    return self._update_art_mode(ip_state)
            except ipcontrol.IPControlError as e:
                _LOGGING.debug("IP Control failed: %s", e)
        rest_info = await self._get_device_info() or None
        ip_state = ipcontrol.check_refused_standby(self.host, ip_state, refused, rest_info)
        if ip_state == ipcontrol.POWER_STANDBY:
            return self._update_art_mode(ip_state)
        artmode = None
        if rest_info and rest_info.get("device", {}).get("PowerState", "on") in ("on", "standby"):
            artmode = await self._try_get_artmode()
        return self._update_art_mode(ipcontrol.derive_power_state(rest_info, artmode, ip_state))

    def _update_art_mode(self, power_state: str) -> str:
        """
        keep art_mode in step with the power state. Art API 6.0 (2022 Frame firmware from 2026-11)
        sends no go_to_standby event, and reports art mode on while in standby
        """
        if power_state in (ipcontrol.POWER_ART, ipcontrol.POWER_TV, ipcontrol.POWER_STANDBY, ipcontrol.POWER_OFF):
            self.art_mode = power_state == ipcontrol.POWER_ART
        return power_state
        
    def watch_power_state(
        self,
        callback: Callable[[str, Optional[str]], Optional[Awaitable[None]]],
        ip_control: Optional[ipcontrol.SamsungTVAsyncIPControl] = None,
        confirm: int = 2,
        trust_events: bool = True,
    ) -> "asyncio.Task[None]":
        """
        Call callback(new_state, old_state) whenever get_power_state() changes, until stop_watching()
        or close(). States are 'off', 'standby', 'tv', 'art' or 'on' (on, art mode unknown); the first
        call has old_state None. Returns the background task.

        Some TV's send no standby or wake events (art API 6.0, 2025 models), so this polls: every
        WATCH_FAST_INTERVAL seconds for WATCH_FAST_PERIOD after a change, then every WATCH_SLOW_INTERVAL.
        Art events (art_mode_changed, go_to_standby, wakeup) trigger a check straight away, and
        auto_reconnect keeps the art channel listening for them.
        confirm: a new state is only reported after this many checks in a row agree, so the brief
        in between states while the TV wakes or goes to standby are not reported.
        trust_events: when the first check after an art event agrees with it (go_to_standby and standby,
        wakeup and on, tv or art when ip_control is given, art_mode_changed on and art), report it straight away without waiting
        for the confirm checks.
        ip_control: optional paired SamsungTVAsyncIPControl, the most reliable source, see get_power_state()
        """
        self.stop_watching()
        self._power_hint = asyncio.Event()
        self._hinted_state = None
        self._watch_task = asyncio.ensure_future(
            self._watch_power_state(callback, ip_control, max(confirm, 1), trust_events)
        )
        return self._watch_task

    @staticmethod
    def _state_from_event(sub_event: str, data: dict) -> Optional[str]:
        """
        The power state an art event announces, for watch_power_state(). art_mode_changed off gives
        None: art API 6.0 sends it on the way to standby too, so it does not mean TV mode.
        """
        if sub_event == 'go_to_standby':
            return ipcontrol.POWER_STANDBY
        if 'wakeup' in sub_event:
            return _AWAKE
        if sub_event in ('art_mode_changed', 'set_artmode_status'):
            if data.get('value', data.get('status')) == 'on':
                return ipcontrol.POWER_ART
        return None

    def stop_watching(self) -> None:
        """stop watch_power_state()"""
        if self._watch_task is not None and self._watch_task is not asyncio.current_task():
            self._watch_task.cancel()
        self._watch_task = None
        self._power_hint = None

    async def _check_power_state(self, ip_control: Optional[ipcontrol.SamsungTVAsyncIPControl]) -> Optional[str]:
        try:
            return await asyncio.wait_for(self.get_power_state(ip_control), WATCH_CHECK_TIMEOUT)
        except asyncio.TimeoutError:
            # a slow answer is not an answer: get_power_state() itself says off when the TV can't be reached
            _LOGGING.debug("%s: power state check took more than %ss, skipped", self.host, WATCH_CHECK_TIMEOUT)
            return None

    async def _watch_power_state(
        self,
        callback: Callable[[str, Optional[str]], Optional[Awaitable[None]]],
        ip_control: Optional[ipcontrol.SamsungTVAsyncIPControl],
        confirm: int,
        trust_events: bool = True,
    ) -> None:
        loop = asyncio.get_running_loop()
        fast_until = loop.time() + WATCH_FAST_PERIOD
        candidate: Optional[str] = None
        seen = 0
        # stop_watching() (eg from the callback) or a new watch_power_state() ends this one
        while self._watch_task is asyncio.current_task():
            hint = self._power_hint
            hinted, self._hinted_state = self._hinted_state, None
            if hint is not None:
                hint.clear()
            try:
                state = await self._check_power_state(ip_control)
            except Exception as e:
                _LOGGING.debug("%s: power state check failed: %r", self.host, e)
                state = None
            if state is not None and state != self.power_state:
                seen = seen + 1 if state == candidate else 1
                candidate = state
                # the first state is reported straight away, later ones once confirmed
                agrees = trust_events and (state == hinted or (
                    # without IP Control the mode right after a wakeup can still be stale
                    hinted == _AWAKE and ip_control is not None and state in _AWAKE_STATES
                ))
                if self.power_state is None or seen >= confirm or agrees:
                    old, self.power_state = self.power_state, state
                    candidate, seen = None, 0
                    fast_until = loop.time() + WATCH_FAST_PERIOD
                    try:
                        awaitable = callback(state, old)
                        if awaitable:
                            await awaitable
                    except Exception:
                        _LOGGING.exception("Error in power state callback")
            else:
                candidate, seen = None, 0
            interval = WATCH_FAST_INTERVAL if candidate or loop.time() < fast_until else WATCH_SLOW_INTERVAL
            if hint is None or self._watch_task is not asyncio.current_task():
                return
            try:
                await asyncio.wait_for(hint.wait(), interval)
                fast_until = loop.time() + WATCH_FAST_PERIOD
            except asyncio.TimeoutError:
                pass

    async def on(self) -> bool:
        data = await self._get_device_info()
        return helper.rest_power_state(data) == 'on'
        
    async def is_artmode(self) -> bool:
        return await self.on() and bool(self.art_mode)
        
    async def in_artmode(self, ip_control: Optional[ipcontrol.SamsungTVAsyncIPControl] = None) -> bool:
        """
        True if the TV is in art mode
        ip_control: optional paired SamsungTVAsyncIPControl, the only source that tells standby from art mode
        when REST is not sure, see get_power_state()
        """
        if ip_control is not None:
            return await self.get_power_state(ip_control) == ipcontrol.POWER_ART
        data = await self._get_device_info()
        power = helper.rest_power_state(data)
        # 2025+ Frames report PowerState 'standby' while in art mode (issue #33)
        if power == "on" or (power == "standby" and ipcontrol.model_year(data) >= 25):
            return await self.get_artmode() == 'on'
        # in standby art API 6.0 says art mode is on, and sends no go_to_standby event
        self.art_mode = False
        return False
        
    async def get_api_version(self):
        try:
            # new api first, it answers quickly with an error on old TV's
            data = await self._send_art_request(
                {"request": "api_version"}
            )
        except exceptions.ResponseError:
            data = None
        if not data:
            data = await self._send_art_request(
                {"request": "get_api_version"}
            )
        data = self._check_reply(data)
        self._api_version = data["version"]
        return data["version"]

    async def get_capabilities(self, refresh: bool = False) -> capabilities.ArtCapabilities:
        """
        what this TV's art app can do: the requests its art API version accepts, and the get_device_info
        flags (sensors, My Shelf and so on). Read once and kept, refresh=True reads it again
        """
        cached = getattr(self, "_capabilities", None)
        if cached is not None and not refresh:
            return cached
        if refresh or getattr(self, "_api_version", None) is None:
            await self.get_api_version()
        try:
            device_info = await self.get_device_info()
        except (exceptions.ResponseError, exceptions.ArtTimeoutError) as e:
            # 2017/2018 Frames have no get_device_info
            _LOGGING.debug("no art device info: %s", e)
            device_info = {}
        self._capabilities = capabilities.ArtCapabilities(self._api_version, device_info)
        return self._capabilities

    async def _open_d2d_connection(self, conn_info, secured=None):
        """connect to the socket the TV named in conn_info for a thumbnail or upload transfer"""
        if secured is None:
            secured = conn_info.get("secured", False)
        if secured:
            await asyncio.sleep(helper.D2D_SECURED_CONNECT_DELAY)
        return await asyncio.open_connection(conn_info["ip"], int(conn_info["port"]), ssl=get_ssl_context() if secured else None)

    async def _legacy_api(self) -> bool:
        """2017/2018 Frames (art API below 2) upload and send thumbnails in one websocket message"""
        if getattr(self, "_api_version", None) is None:
            try:
                await self.get_api_version()
            except Exception as e:
                _LOGGING.debug("could not get art api version: %s", e)
                return False
        return helper.is_legacy_art_api(self._api_version)

    async def get_device_info(self):
        data = await self._send_art_request(
            {"request": "get_device_info"}
        )
        data = self._check_reply(data)
        return data

    async def available(self, category=None, timeout=10):
        '''
        category is 'MY-C0004' or 'MY-C0002' where 4 is favourites, 2 is my pictures, and 8 is store
        '''
        data = await self._send_art_request(
            {"request": "get_content_list", "category": category},
            timeout=timeout
        )
        data = self._check_reply(data)
        return [ v for v in helper.parse_json_string(data["content_list"], []) if v["category_id"] == category] if category else helper.parse_json_string(data["content_list"], [])

    async def get_current(self):
        data = await self._send_art_request(
            {"request": "get_current_artwork"}
        )
        data = self._check_reply(data)
        return data
        
    async def set_favourite(self, content_id, status="on"):
        status = "on" if is_true(status) else "off"
        data = await self._send_art_request(
            {   "request": "change_favorite",
                "content_id": content_id,
                "status": status},
            wait_for_event = "favorite_changed"
        )
        data = self._check_reply(data)
        return data
        
    async def _artmode_settings_one_by_one(self, setting=''):
        """the get_artmode_settings list, from the requests art API 2.03 has for each setting"""
        items = []
        for item in helper.ART_SETTINGS_REQUESTED_ONE_BY_ONE:
            if setting and item != setting:
                continue
            try:
                data = await self._send_art_request({"request": "get_{}".format(item)})
            except exceptions.ResponseError as e:
                _LOGGING.debug("get_%s: %s", item, e)
                continue
            if data:
                # brightness_sensor_setting sends its value as status
                values = dict(data, value=data["status"]) if "value" not in data and "status" in data else data
                items.append(dict({"item": item}, **{k: values[k] for k in ("value", "min", "max", "valid_values") if k in values}))
        return items

    async def get_artmode_settings(self, setting=''):
        '''
        setting can be any of 'brightness', 'color_temperature', 'motion_sensitivity',
        'motion_timer', or 'brightness_sensor_setting'
        art API 4.3.4.0 (2022) added get_artmode_settings, earlier versions (2.03) return error -9, so the
        list is built from get_brightness and get_color_temperature, which they answer
        '''
        await self._legacy_api()   # reads the art api version
        if helper.has_artmode_settings(getattr(self, "_api_version", None)):
            try:
                data = await self._send_art_request(
                    {"request": "get_artmode_settings"}
                )
                data = self._check_reply(data)
                data = helper.parse_json_string(data["data"], {})
            except exceptions.ResponseError:
                data = await self._artmode_settings_one_by_one(setting)
                if not data:
                    raise
        else:
            data = await self._artmode_settings_one_by_one(setting)
            data = self._check_reply(data)
        return next(iter(item for item in data if item['item'] == setting), data)

    async def _slideshow_request(self, action, fields=None):
        """
        get or set the slideshow. Art API 2.03 (2021) calls it auto_rotation and 4.3.4.0 (2022) renamed it
        slideshow, each TV fails the other name (error -9 or no answer), so send the name that works
        """
        if self._slideshow_name is None:
            await self._legacy_api()   # reads the art api version
            self._slideshow_name = helper.slideshow_name(getattr(self, "_api_version", None))
        error = None
        for name in (self._slideshow_name, "slideshow" if self._slideshow_name == "auto_rotation" else "auto_rotation"):
            try:
                data = await self._send_art_request(dict({"request": "{}_{}_status".format(action, name)}, **(fields or {})))
            except exceptions.ResponseError as e:
                data, error = None, e
            if data:
                self._slideshow_name = name
                return data
        if error:
            raise error
        raise exceptions.art_timeout_error("{} did not answer {}_slideshow_status".format(self.host, action))

    @staticmethod
    def _slideshow_fields(duration, type, category):
        return {"value": str(duration) if duration > 0 else "off", "category_id": "MY-C000{}".format(category),
                "type": "shuffleslideshow" if type else "slideshow"}

    async def get_auto_rotation_status(self):
        return await self._slideshow_request("get")

    async def set_auto_rotation_status(self, duration=0, type=True, category=2):
        '''
        duration is "off" or "number" where number is duration in minutes. set 0 for 'off'
        slide show type can be "slideshow" or "shuffleslideshow", set True for shuffleslideshow
        category is 'MY-C0004' or 'MY-C0002' where 4 is favourites, 2 is my pictures, and 8 is store
        '''
        return await self._slideshow_request("set", self._slideshow_fields(duration, type, category))

    async def get_slideshow_status(self):
        return await self._slideshow_request("get")

    async def set_slideshow_status(self, duration=0, type=True, category=2):
        '''
        duration is "off" or "number" where number is duration in minutes. set 0 for 'off'
        slide show type can be "slideshow" or "shuffleslideshow", set True for shuffleslideshow
        category is 'MY-C0004' or 'MY-C0002' where 4 is favourites, 2 is my pictures, and 8 is store
        '''
        return await self._slideshow_request("set", self._slideshow_fields(duration, type, category))

    async def get_available_slideshow_intervals(self):
        '''
        the slideshow intervals the TV offers, as a list of strings in minutes (eg
        ['3', '15', '60', '720', '1440', '10080']). The set depends on the TV's flash size and
        whether an art-mode time limit is enabled. Art API 6.0 only.
        '''
        data = await self._send_art_request(
            {"request": "get_available_slideshow_intervals"}
        )
        data = self._check_reply(data)
        return helper.parse_json_string(data["slideshow_interval"], [])

    async def get_myphoto_available_memory(self):
        '''
        the storage left for uploaded photos, as {'available_memory_byte': int (bytes),
        'is_system_memory_insufficient': bool}. Art API 6.0 only.
        '''
        data = await self._send_art_request(
            {"request": "get_myphoto_available_memory"}
        )
        data = self._check_reply(data)
        return {k: data[k] for k in ("available_memory_byte", "is_system_memory_insufficient") if k in data}

    async def get_brightness(self):
        # art API 4.3.4.0 (2022) only answers get_artmode_settings, earlier versions return error -9 for it
        await self._legacy_api()   # reads the art api version
        if helper.has_artmode_settings(getattr(self, "_api_version", None)):
            with contextlib.suppress(exceptions.ResponseError):
                return await self.get_artmode_settings('brightness')
        data = await self._send_art_request(
            {"request": "get_brightness"}
        )
        data = self._check_reply(data)
        return data

    async def set_brightness(self, value):
        # "0" to "10"
        data = await self._send_art_request(
            {"request": "set_brightness", "value": value}
        )
        data = self._check_reply(data)
        return data

    async def reset_brightness(self):
        '''reset art-mode brightness to its default, returns the brightness after the reset'''
        data = await self._send_art_request(
            {"request": "reset_brightness"}
        )
        data = self._check_reply(data)
        return data.get("brightness_value")

    ART_PICTURE_MODE_ART = 0
    ART_PICTURE_MODE_PHOTO = 1

    async def get_art_picture_mode(self):
        '''
        the art-mode picture mode, as an integer: 0 = Art, 1 = Photo (the Tizen
        ScreenManagerAmbientScreenPictureType enum, which also has -1 = Invalid). A failed read also
        returns 0, so 0 does not strictly prove the read worked. Newer art API only (4.3.4.0 and 6.0).
        '''
        data = await self._send_art_request(
            {"request": "get_art_picture_mode"}
        )
        data = self._check_reply(data)
        return data.get("art_picture_mode", 0)

    async def set_art_picture_mode(self, mode):
        '''
        set the art-mode picture mode. mode is the integer 0 = Art or 1 = Photo (-1 Invalid is
        rejected). Newer art API only (4.3.4.0 and 6.0). While the TV's picture-setting mode is
        active the value is stored and applied later, but the TV still replies success.
        '''
        data = await self._send_art_request(
            {"request": "set_art_picture_mode", "art_picture_mode": mode}
        )
        data = self._check_reply(data)
        return data

    async def get_color_temperature(self):
        # art API 4.3.4.0 (2022) only answers get_artmode_settings, earlier versions return error -9 for it
        await self._legacy_api()   # reads the art api version
        if helper.has_artmode_settings(getattr(self, "_api_version", None)):
            with contextlib.suppress(exceptions.ResponseError):
                return await self.get_artmode_settings('color_temperature')
        data = await self._send_art_request(
            {"request": "get_color_temperature"}
        )
        data = self._check_reply(data)
        return data

    async def set_color_temperature(self, value):
        # "-5" to "5"
        data = await self._send_art_request(
            {"request": "set_color_temperature", "value": value}
        )
        data = self._check_reply(data)
        return data
        
    async def set_brightness_sensor_setting(self, value):
        value = "on" if is_true(value) else "off"
        data = await self._send_art_request(
            {"request": "set_brightness_sensor_setting", "value": value}
        )
        data = self._check_reply(data)
        return data
        
    async def set_motion_timer(self, value):
        # "off", "5", "15", "30", "60", "120","240" 
        data = await self._send_art_request(
            {"request": "set_motion_timer", "value": value}
        )
        data = self._check_reply(data)
        return data
        
    async def set_motion_sensitivity(self, value):
        # "1" to "3"
        data = await self._send_art_request(
            {"request": "set_motion_sensitivity", "value": value}
        )
        data = self._check_reply(data)
        return data
 
    @staticmethod
    async def _close_d2d(writer: asyncio.StreamWriter) -> None:
        """close a thumbnail or upload transfer socket and wait (briefly) until it is closed"""
        writer.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(writer.wait_closed(), D2D_CLOSE_TIMEOUT)

    @staticmethod
    async def _read_thumbnail_header(reader, content_id, eof_ok=False):
        try:
            header_len = int.from_bytes(await reader.readexactly(4), "big")
        except asyncio.IncompleteReadError as e:
            if e.partial:
                raise
            if eof_ok:
                return None
            # the TV closed the socket without sending anything, seen for some Art Store items
            raise exceptions.ThumbnailUnavailableError(content_id) from e
        return json.loads(await reader.readexactly(header_len))

    async def _read_thumbnail_stream(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, requested: List[str]
    ) -> Dict[str, bytes]:
        """the thumbnails get_thumbnail_list() and get_photo_filter_thumbnail_list() send, closes the socket"""
        thumbnail_data_dict: Dict[str, bytes] = {}
        try:
            total_num_thumbnails = 1
            current_thumb = -1
            while current_thumb+1 < total_num_thumbnails:
                # the TV leaves out items it has no thumbnail for and closes the socket early
                header = await self._read_thumbnail_header(reader, requested, eof_ok=bool(thumbnail_data_dict))
                if header is None:
                    break
                thumbnail_data_len = int(header["fileLength"])
                current_thumb = int(header["num"])
                total_num_thumbnails = int(header["total"])
                filename = "{}.{}".format(header["fileID"], header["fileType"])
                thumbnail_data_dict[filename] = await reader.readexactly(thumbnail_data_len)
        finally:
            await self._close_d2d(writer)
        helper.log_missing_thumbnails(self.host, requested, thumbnail_data_dict)
        return thumbnail_data_dict

    async def get_thumbnail_list(self, content_id_list=()):
        if isinstance(content_id_list, str):
            content_id_list=[content_id_list]
        requested = list(content_id_list)
        await self._legacy_api()   # reads the art api version
        version = getattr(self, "_api_version", None)
        if not self._thumbnail_list_only and version is not None and not helper.uses_thumbnail_list(version):
            # art API 2.03 sends get_thumbnail_list to its get_thumbnail handler, which only reads content_id,
            # so it fails with error -1 for every item: ask for them one by one instead
            return await self.get_thumbnail(requested, as_dict=True)
        data = await self._send_art_request(
            {
                "request": "get_thumbnail_list",
                "content_id_list": [{"content_id": id} for id in requested],
                "conn_info": {
                    "d2d_mode": "socket",
                    "connection_id": random.randrange(4 * 1024 * 1024 * 1024),
                    "id": self.get_uuid(),
                }
            }
        )
        data = self._check_reply(data)
        conn_info = helper.parse_json_string(data["conn_info"], {})
        reader, writer = await self._open_d2d_connection(conn_info)
        return await self._read_thumbnail_stream(reader, writer, requested)

    async def get_photo_filter_thumbnail_list(self, filter_id_list=()):
        '''
        the preview thumbnails (.webp) for photo filters, as {'<filter_id>.webp': bytes}. filter_id
        values are those returned by get_photo_filter_list. Like get_thumbnail_list, the images arrive
        over the content-sharing socket, and the TV leaves out any filter_id it has no thumbnail for.
        Photo filters are a 2022+ feature (art API 4.3.4.0 and 6.0); the 2021's 2.03 does not have it.
        '''
        if isinstance(filter_id_list, str):
            filter_id_list = [filter_id_list]
        requested = list(filter_id_list)
        data = await self._send_art_request(
            {
                "request": "get_photo_filter_thumbnail_list",
                "filter_id_list": [{"filter_id": id} for id in requested],
                "conn_info": {
                    "d2d_mode": "socket",
                    "connection_id": random.randrange(4 * 1024 * 1024 * 1024),
                    "id": self.get_uuid(),
                }
            }
        )
        data = self._check_reply(data)
        conn_info = helper.parse_json_string(data["conn_info"], {})
        reader, writer = await self._open_d2d_connection(conn_info)
        return await self._read_thumbnail_stream(reader, writer, requested)

    async def get_thumbnail(self, content_id_list=(), as_dict=False):
        if isinstance(content_id_list, str):
            content_id_list=[content_id_list]
        if not self._thumbnail_list_only:
            await self._legacy_api()   # reads the art api version
            self._thumbnail_list_only = helper.uses_thumbnail_list(getattr(self, "_api_version", None))
        if self._thumbnail_list_only:
            thumbnails = await self.get_thumbnail_list(content_id_list)
            return thumbnails if as_dict else list(thumbnails.values()) if len(content_id_list) > 1 else next(iter(thumbnails.values()), None)
        thumbnail_data_dict: Dict[str, bytes] = {}
        thumbnail_data = None
        for content_id in content_id_list:
            data = await self._send_art_request(
                {
                    "request": "get_thumbnail",
                    "content_id": content_id,
                    "conn_info": {
                        "d2d_mode": "socket",
                        "connection_id": random.randrange(4 * 1024 * 1024 * 1024),
                        "id": self.get_uuid()
                    }
                }
            )
            if data is None and not thumbnail_data_dict and not await self._legacy_api():
                # newer TV's (seen on a 2022 Frame) don't answer get_thumbnail at all
                _LOGGING.info("%s did not answer get_thumbnail, using get_thumbnail_list", self.host)
                self._thumbnail_list_only = True
                return await self.get_thumbnail(content_id_list, as_dict)
            data = self._check_reply(data)
            if data.get("binary"):
                # older art API's send the thumbnail inline
                thumbnail_data = bytes(data["binary"])
                thumbnail_data_dict[helper.thumbnail_name(content_id, thumbnail_data)] = thumbnail_data
                continue
            conn_info = helper.parse_json_string(data["conn_info"], {})
            reader, writer = await self._open_d2d_connection(conn_info, secured=False)
            try:
                header = await self._read_thumbnail_header(reader, content_id)
                thumbnail_data = await reader.readexactly(int(header["fileLength"]))
            except exceptions.ThumbnailUnavailableError:
                if len(content_id_list) == 1:
                    raise
                continue    # keep the others
            finally:
                await self._close_d2d(writer)
            filename = "{}.{}".format(header["fileID"], header["fileType"])
            thumbnail_data_dict[filename] = thumbnail_data
        if content_id_list and not thumbnail_data_dict:
            raise exceptions.ThumbnailUnavailableError(content_id_list)
        helper.log_missing_thumbnails(self.host, content_id_list, thumbnail_data_dict)
        return thumbnail_data_dict if as_dict else list(thumbnail_data_dict.values()) if len(content_id_list) > 1 else thumbnail_data

    async def upload(self, file, matte="shadowbox_polar", portrait_matte="shadowbox_polar", file_type="png", date=None, timeout=30, CHUNK_SIZE=64*1024):
        '''
        NOTE: both id's and request_id have to be the same

        Handle uploading images from different source types.
        An image can be one of:
            a) a file path to an image on the local disk
            b) a url for an image on the web
            c) a series of bytes being directly passed to this method
        Both a) and b) will be passed as strings, so we use urlparse to see if it has a scheme,
        which makes it a URL.
        High quality images will be large, and reading them into memory can be inefficient, so we
        define several methods above to yield their contents in CHUNK_SIZE pieces.
        '''
        async def _bytes_chunker(data):
            '''
            Return the bytes in CHUNK_SIZE pieces
            '''
            for pos in range(0, len(data)+1, CHUNK_SIZE):
                yield data[pos: pos+CHUNK_SIZE]

        async def _stream_chunker(url):
            '''
            Stream the image, yielding CHUNK_SIZE pieces
            '''
            async with aiohttp.ClientSession().get(url) as response:
                response.raise_for_status()  # Raise an exception for bad status codes
                async for chunk in response.content.iter_chunked(CHUNK_SIZE):
                    yield chunk

        async def _file_chunker(pth):
            '''
            Read the image file, yielding CHUNK_SIZE pieces
            '''
            with open(pth, "rb") as f:
                while True:
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        break  # End of file
                    yield chunk

        if isinstance(file, str):
            pth = Path(file)
            file_name = pth.stem
            file_type = pth.suffix[1:]
            
            # Check if the string is a URL for a remote image file
            url_parts = urlparse(file)
            if url_parts.scheme in ("http", "https"):   # a windows path such as D:\art.jpg has scheme "d"
                async with aiohttp.ClientSession().head(file) as resp:
                    resp.raise_for_status()  # Raise an exception for bad status codes
                    file_size = int(resp.headers.get("Content-Length", 0))
                chunker = _stream_chunker
            else:
                # It must be a file path
                file_size = pth.stat().st_size
                chunker = _file_chunker
        else:
            # Received the raw bytes for an image. `file_type` must be passed if it is not `.png`
            file_size = len(file)
            chunker = _bytes_chunker

        file_type = file_type.lower()
        if file_type == "jpeg":
            file_type = "jpg"

        if date is None:
            date = datetime.now().strftime("%Y:%m:%d %H:%M:%S")

        if await self._legacy_api():
            image = b"".join([chunk async for chunk in chunker(file)])
            return await self._upload_binary(image, matte, file_type, timeout)

        data = await self._send_art_request(
            {
                "request": "send_image",
                "file_type": file_type,
                "request_id" : self.get_uuid(),
                "id": self.art_uuid,
                "conn_info": {
                    "d2d_mode": "socket",
                    "connection_id": random.randrange(4 * 1024 * 1024 * 1024),
                    "id": self.art_uuid,
                },
                "image_date": date,
                "matte_id": matte or "none",
                "portrait_matte_id": portrait_matte or "none",
                "file_size": file_size,
            }
        )
        data = self._check_reply(data)
        waiter = _UploadWaiter(self.art_uuid)
        self._upload_waiters.append(waiter)
        conn_info = helper.parse_json_string(data["conn_info"], {})
        header = json.dumps(
            {
                "num": 0,
                "total": 1,
                "fileLength": file_size,
                "fileName": "dummy",
                "fileType": file_type,
                "secKey": conn_info["key"],
                "version": "0.0.1",
            }
        )

        try:
            reader, writer = await self._open_d2d_connection(conn_info)
        except Exception:
            self._upload_waiters.remove(waiter)
            raise
        try:
            writer.write(len(header).to_bytes(4, "big"))
            writer.write(header.encode("ascii"))
            # Send the image contents in chunks
            async for chunk in chunker(file):
                writer.write(chunk)
                await writer.drain()
        except BaseException:
            self._upload_waiters.remove(waiter)
            raise
        finally:
            await self._close_d2d(writer)
        data = await self._wait_for_image_added(waiter, timeout)
        return data["content_id"] if data else None

    async def _upload_binary(self, data, matte, file_type, timeout=10):
        """upload in one binary websocket message, as SmartThings does on older art API's (0.97, 1.07)"""
        request = {
            "request": "send_image",
            "file_type": "JPEG" if file_type == "jpg" else file_type.upper(),
            "matte_id": matte or "none",
            "id": self.get_uuid(),
        }
        self.pending_requests["image_added"] = asyncio.Future()
        await self.start_listening()
        assert self.connection
        await self.connection.send(helper.binary_send_image(request, data))
        response = await self.wait_for_response("image_added", timeout=timeout)
        return response["content_id"] if response else None

    async def delete(self, content_id):
        await self.delete_list([content_id])

    async def delete_list(self, content_ids):
        content_id_list = [{"content_id": item} for item in content_ids]
        await self._send_art_request(
            {   "request": "delete_image_list",
                "content_id_list": content_id_list
            }
        )

    async def select_image(self, content_id, category=None, show=True):
        await self._send_art_request(
            {
                "request": "select_image",
                "category_id": category,
                "content_id": content_id,
                "show": show,
            }
        )

    async def get_artmode(self):
        data = await self._send_art_request(
            {
                "request": "get_artmode_status",
            }
        )
        data = self._check_reply(data)
        return data["value"]

    async def set_artmode(
        self,
        mode,
        timeout: float = ART_RESPONSE_TIMEOUT,
        ip_control: Optional[ipcontrol.SamsungTVAsyncIPControl] = None,
    ) -> bool:
        """
        turn art mode on or off, True when the TV reported the new mode within timeout
        The TV answers with our request id, or only sends art_mode_changed (art API 2.03 does that
        for 'on'), so either counts. Art API 6.0 ignores the request while it boots, so False can mean
        try again later.
        ip_control: optional paired SamsungTVAsyncIPControl, used if the art channel did not switch
        """
        mode = "on" if is_true(mode) else "off"
        if await self._set_artmode_art_channel(mode, timeout):
            return True
        if ip_control is None:
            return False
        _LOGGING.debug("art channel did not switch art mode %s, trying IP Control", mode)
        await ip_control.async_call("set_artmode", mode == "on")
        return await ip_control.async_call("get_artmode") == mode

    async def _set_artmode_art_channel(self, mode: str, timeout: float) -> bool:
        reported = asyncio.get_running_loop().create_future()
        waiter = (mode, reported)
        self._artmode_waiters.append(waiter)
        request_data = {"request": "set_artmode_status", "value": mode, "id": self.get_uuid()}
        reply = asyncio.ensure_future(self._send_art_request(request_data, timeout=timeout, count_timeout=False))
        try:
            done, _ = await asyncio.wait({reply, reported}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if reported in done:
                return True
            if reply in done:
                data = reply.result()     # raises ResponseError if the TV refused
                if data is not None:
                    return data.get("status", data.get("value", mode)) == mode
            return False
        finally:
            self._artmode_waiters.remove(waiter)
            if not reply.done():
                reply.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await reply
                self.pending_requests.pop(request_data["id"], None)
        
    async def get_rotation(self):
        data = await self._send_art_request(
            {"request": "get_current_rotation"}
        )
        data = self._check_reply(data)
        return data.get("current_rotation_status",0)

    async def get_photo_filter_list(self):
        data = await self._send_art_request(
            {"request": "get_photo_filter_list"}
        )
        data = self._check_reply(data)
        return helper.parse_json_string(data["filter_list"], [])

    async def set_photo_filter(self, content_id, filter_id):
        await self._send_art_request(
            {
                "request": "set_photo_filter",
                "content_id": content_id,
                "filter_id": filter_id,
            }
        )

    async def get_matte_list(self, include_colour=False):
        data = await self._send_art_request(
            {"request": "get_matte_list"}
        )
        data = self._check_reply(data)
        return helper.parse_matte_list(data, include_colour)

    async def get_content_matte_list(self, category_id, sub_category_id=None):
        '''
        the current matte of each artwork in a category, as a list of
        {'content_id', 'matte_id', 'portrait_matte_id'}. category_id is required (eg 'MY-C0002' for
        my pictures, 'MY-C0004' for favourites); sub_category_id narrows it where the TV uses sub
        categories. Newer art API only (4.3.4.0 and 6.0); the 2021 (2.03) does not have it.
        '''
        art_request = {"request": "get_content_matte_list", "category_id": category_id}
        if sub_category_id:
            art_request["sub_category_id"] = sub_category_id
        data = await self._send_art_request(art_request)
        data = self._check_reply(data)
        return helper.parse_json_string(data["content_matte_list"], [])

    async def change_matte(self, content_id, matte_id=None, portrait_matte=None):
        '''
        matte is name_color eg flexible_polar or none
        NOTE: Not all mattes can be set for all image sizes!
        '''
        art_request = {
                        "request": "change_matte",
                        "content_id": content_id,
                        "matte_id": matte_id or 'none',
                      }
        if portrait_matte:
            art_request["portrait_matte_id"] = portrait_matte
        await self._send_art_request(art_request)
