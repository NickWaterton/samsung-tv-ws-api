"""
The art channel requests, written once for both clients (sans-I/O).

Each command is a generator: it yields an ArtRequest, is sent the TV's reply (None when there was
none), or has the request's exception thrown into it, and returns the result. SamsungTVArt._run()
and SamsungTVAsyncArt._run() send the requests, so the request names, fields, fallbacks between art
API versions and reply parsing live here, and the clients only do the I/O. Commands that need
sockets or events (thumbnails, uploads, set_artmode, power state) stay in the clients.

A command may change the client's cached state (_api_version, _slideshow_name, _capabilities).

Copyright (C) 2026 Nick Waterton <n.waterton@outlook.com>

SPDX-License-Identifier: LGPL-3.0
"""

import contextlib
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Generator, List, Optional, TypeVar

from . import capabilities, exceptions, helper
from .helper import is_true

_LOGGING = logging.getLogger(__name__)

_T = TypeVar("_T")
Reply = Optional[Dict[str, Any]]


@dataclass
class ArtRequest:
    """one art request: the request fields, plus how to wait for its answer"""

    data: Dict[str, Any]
    wait_for_event: Optional[str] = None
    timeout: Optional[float] = None
    send_kwargs: Dict[str, Any] = field(default_factory=dict)

    def kwargs(self) -> Dict[str, Any]:
        kwargs = dict(self.send_kwargs)
        if self.wait_for_event is not None:
            kwargs["wait_for_event"] = self.wait_for_event
        if self.timeout is not None:
            kwargs["timeout"] = self.timeout
        return kwargs


Command = Generator[ArtRequest, Reply, _T]


def request(name: str, **fields: Any) -> ArtRequest:
    return ArtRequest(dict({"request": name}, **fields))


def simple(client: Any, name: str, **fields: Any) -> Command[Dict[str, Any]]:
    """send one request, return its reply (raises when there is none)"""
    data = yield request(name, **fields)
    return client._check_reply(data)  # type: ignore[no-any-return]


def no_reply(name: str, **fields: Any) -> Command[Reply]:
    """send one request that some TV's don't answer, return the reply or None"""
    data = yield request(name, **fields)
    return data


# -- art API version and capabilities

def get_api_version(client: Any) -> Command[str]:
    try:
        # new api first, it answers quickly with an error on old TV's
        data = yield request("api_version")
    except exceptions.ResponseError:
        data = None
    if not data:
        # old api, gets no answer on new TV's
        data = yield request("get_api_version")
    data = client._check_reply(data)
    client._api_version = data["version"]
    return data["version"]  # type: ignore[no-any-return]


def legacy_api(client: Any) -> Command[bool]:
    """2017/2018 Frames (art API below 2) upload and send thumbnails in one websocket message"""
    if getattr(client, "_api_version", None) is None:
        try:
            yield from get_api_version(client)
        except Exception as e:
            _LOGGING.debug("could not get art api version: %s", e)
            return False
    return helper.is_legacy_art_api(client._api_version)


def get_capabilities(client: Any, refresh: bool = False) -> Command[capabilities.ArtCapabilities]:
    cached = getattr(client, "_capabilities", None)
    if cached is not None and not refresh:
        return cached  # type: ignore[no-any-return]
    if refresh or getattr(client, "_api_version", None) is None:
        yield from get_api_version(client)
    try:
        device_info = yield from simple(client, "get_device_info")
    except (exceptions.ResponseError, exceptions.TimeoutError) as e:
        # 2017/2018 Frames have no get_device_info
        _LOGGING.debug("no art device info: %s", e)
        device_info = {}
    client._capabilities = capabilities.ArtCapabilities(client._api_version, device_info)
    return client._capabilities  # type: ignore[no-any-return]


# -- content

def available(client: Any, category: Optional[str] = None, timeout: Optional[float] = None) -> Command[List[Dict[str, Any]]]:
    req = request("get_content_list", category=category)
    req.timeout = timeout
    data = client._check_reply((yield req))
    content = helper.parse_json_string(data["content_list"], [])
    return [v for v in content if v["category_id"] == category] if category else content


def set_favourite(client: Any, content_id: str, status: Any = "on") -> Command[Dict[str, Any]]:
    req = request("change_favorite", content_id=content_id, status="on" if is_true(status) else "off")
    req.wait_for_event = "favorite_changed"
    return client._check_reply((yield req))  # type: ignore[no-any-return]


def select_image(content_id: str, category: Optional[str] = None, show: bool = True) -> Command[Reply]:
    return (yield from no_reply("select_image", category_id=category, content_id=content_id, show=show))


def delete_list(content_ids: List[str]) -> Command[Reply]:
    """the reply, which lists the content ids the TV deleted (some TV's send none)"""
    return (yield from no_reply("delete_image_list", content_id_list=[{"content_id": item} for item in content_ids]))


# -- art mode settings

def _artmode_settings_one_by_one(client: Any, setting: str = "") -> Command[List[Dict[str, Any]]]:
    """the get_artmode_settings list, from the requests art API 2.03 has for each setting"""
    items = []
    for item in helper.ART_SETTINGS_REQUESTED_ONE_BY_ONE:
        if setting and item != setting:
            continue
        try:
            data = yield request("get_{}".format(item))
        except exceptions.ResponseError as e:
            _LOGGING.debug("get_%s: %s", item, e)
            continue
        if data:
            # brightness_sensor_setting sends its value as status
            values = dict(data, value=data["status"]) if "value" not in data and "status" in data else data
            items.append(dict({"item": item}, **{k: values[k] for k in ("value", "min", "max", "valid_values") if k in values}))
    return items


def get_artmode_settings(client: Any, setting: str = "") -> Command[Any]:
    """
    art API 4.3.4.0 (2022) added get_artmode_settings, earlier versions (2.03) return error -9 for it,
    so there the list is built from the request each setting has
    """
    yield from legacy_api(client)   # reads the art api version
    if helper.has_artmode_settings(getattr(client, "_api_version", None)):
        try:
            data = client._check_reply((yield request("get_artmode_settings")))
        except exceptions.ResponseError:
            items = yield from _artmode_settings_one_by_one(client, setting)
            if not items:
                raise
        else:
            if "data" not in data:
                return data
            items = helper.parse_json_string(data["data"], [])
    else:
        items = client._check_reply((yield from _artmode_settings_one_by_one(client, setting)))
    return next(iter(item for item in items if item["item"] == setting), items)


def get_setting(client: Any, setting: str) -> Command[Dict[str, Any]]:
    """
    one art mode setting as {'item', 'value', 'min', 'max'}: from get_artmode_settings on art API
    4.3.4.0 and later, which only answer that, otherwise from its own request (eg get_brightness)
    """
    yield from legacy_api(client)   # reads the art api version
    data = None
    if helper.has_artmode_settings(getattr(client, "_api_version", None)):
        with contextlib.suppress(exceptions.ResponseError):
            data = yield from get_artmode_settings(client, setting)
    if not data:
        data = yield request("get_{}".format(setting))
    return client._check_reply(data)  # type: ignore[no-any-return]


def set_value(client: Any, name: str, value: Any) -> Command[Dict[str, Any]]:
    return (yield from simple(client, name, value=value))


def reset_brightness(client: Any) -> Command[Any]:
    data = yield from simple(client, "reset_brightness")
    return data.get("brightness_value")


def get_art_picture_mode(client: Any) -> Command[int]:
    data = yield from simple(client, "get_art_picture_mode")
    return data.get("art_picture_mode", 0)  # type: ignore[no-any-return]


def set_art_picture_mode(client: Any, mode: int) -> Command[Dict[str, Any]]:
    return (yield from simple(client, "set_art_picture_mode", art_picture_mode=mode))


def get_artmode(client: Any) -> Command[str]:
    data = yield from simple(client, "get_artmode_status")
    return data["value"]  # type: ignore[no-any-return]


def get_rotation(client: Any) -> Command[int]:
    data = yield from simple(client, "get_current_rotation")
    return data.get("current_rotation_status", 0)  # type: ignore[no-any-return]


# -- slideshow

def _slideshow_request(client: Any, action: str, fields: Optional[Dict[str, Any]] = None) -> Command[Dict[str, Any]]:
    """
    get or set the slideshow. Art API 2.03 (2021) calls it auto_rotation and 4.3.4.0 (2022) renamed it
    slideshow, each TV fails the other name (error -9 or no answer), so send the name that works
    """
    if client._slideshow_name is None:
        yield from legacy_api(client)   # reads the art api version
        client._slideshow_name = helper.slideshow_name(getattr(client, "_api_version", None))
    error = None
    for name in (client._slideshow_name, "slideshow" if client._slideshow_name == "auto_rotation" else "auto_rotation"):
        try:
            data = yield request("{}_{}_status".format(action, name), **(fields or {}))
        except exceptions.ResponseError as e:
            data, error = None, e
        if data:
            client._slideshow_name = name
            return data
    if error:
        raise error
    raise exceptions.art_timeout_error("{} did not answer {}_slideshow_status".format(client.host, action))


def get_slideshow_status(client: Any) -> Command[Dict[str, Any]]:
    return (yield from _slideshow_request(client, "get"))


def set_slideshow_status(client: Any, duration: int = 0, type: bool = True, category: int = 2) -> Command[Dict[str, Any]]:
    fields = {
        "value": str(duration) if duration > 0 else "off",
        "category_id": "MY-C000{}".format(category),
        "type": "shuffleslideshow" if type else "slideshow",
    }
    return (yield from _slideshow_request(client, "set", fields))


def get_available_slideshow_intervals(client: Any) -> Command[List[str]]:
    data = yield from simple(client, "get_available_slideshow_intervals")
    return helper.parse_json_string(data["slideshow_interval"], [])  # type: ignore[no-any-return]


def get_myphoto_available_memory(client: Any) -> Command[Dict[str, Any]]:
    data = yield from simple(client, "get_myphoto_available_memory")
    return {k: data[k] for k in ("available_memory_byte", "is_system_memory_insufficient") if k in data}


# -- photo filters and mattes

def get_photo_filter_list(client: Any) -> Command[List[Dict[str, Any]]]:
    data = yield from simple(client, "get_photo_filter_list")
    return helper.parse_json_string(data["filter_list"], [])  # type: ignore[no-any-return]


def set_photo_filter(content_id: str, filter_id: str) -> Command[Reply]:
    return (yield from no_reply("set_photo_filter", content_id=content_id, filter_id=filter_id))


def get_matte_list(client: Any, include_colour: bool = False) -> Command[Any]:
    data = yield from simple(client, "get_matte_list")
    return helper.parse_matte_list(data, include_colour)


def get_content_matte_list(client: Any, category_id: str, sub_category_id: Optional[str] = None) -> Command[List[Dict[str, Any]]]:
    fields = {"category_id": category_id}
    if sub_category_id:
        fields["sub_category_id"] = sub_category_id
    data = yield from simple(client, "get_content_matte_list", **fields)
    return helper.parse_json_string(data["content_matte_list"], [])  # type: ignore[no-any-return]


def change_matte(content_id: str, matte_id: Optional[str] = None, portrait_matte: Optional[str] = None) -> Command[Reply]:
    fields = {"content_id": content_id, "matte_id": matte_id or "none"}
    if portrait_matte:
        fields["portrait_matte_id"] = portrait_matte
    return (yield from no_reply("change_matte", **fields))
