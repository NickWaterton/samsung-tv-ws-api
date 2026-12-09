"""
Which art requests each art API version accepts, from the decompiled art app of each:
2.03 (2021 Frame, ArtMSFControl.ParseMessage), 4.3.4.0 (2022 Frame ROM build) and 6.0 (2022 Frame
firmware from November 2026), MobileCommandFactory plus the content-sharing requests.

This matters because 2022 and later Frames (4.3.4.0 and 6.0) do not answer a request they don't know,
so it times out, while 2.03 answers error -9. Knowing the tier lets the library fail at once instead.
Art API versions we have no table for (eg 0.97 and 1.07 on 2017/2018 Frames, or a future 7.0) are not
checked, every request is sent.

Copyright (C) 2026 Nick Waterton <n.waterton@outlook.com>

SPDX-License-Identifier: LGPL-3.0
"""

from typing import Any, Dict, FrozenSet, Optional

TIER_2 = "2.03"
TIER_4 = "4.3.4.0"
TIER_6 = "6.0"

_COMMON = frozenset({
    "change_favorite", "change_matte", "delete_image_list", "get_artmode_status", "get_content_list",
    "get_content_matte_list", "get_current_artwork", "get_current_rotation", "get_device_info",
    "get_matte_list", "get_photo_filter_list", "get_photo_filter_thumbnail_list", "get_sso_login_status",
    "get_subscription_list", "get_thumbnail_list", "preview_image", "reset_brightness", "select_image",
    "send_image", "set_artmode_status", "set_brightness", "set_brightness_sensor_setting",
    "set_color_temperature", "set_motion_sensitivity", "set_motion_timer", "set_photo_filter",
    "stop_preview", "subscribe", "unsubscribe",
})

# 2022 and later: api_version replaced get_api_version, get_artmode_settings replaced the single
# getters, slideshow replaced auto_rotation, and list uploads arrived
_NEW_API = frozenset({
    "api_version", "cancel_image_list", "get_art_picture_mode", "get_artmode_settings",
    "get_slideshow_status", "get_subscription_user_list", "send_image_list", "send_image_list_with_launch",
    "set_art_picture_mode", "set_slideshow_status", "start_preview", "tv_information",
})

ART_REQUESTS: Dict[str, FrozenSet[str]] = {
    TIER_2: _COMMON | {
        "buy_content", "delete_image", "get_api_version", "get_auto_rotation_status", "get_brightness",
        "get_brightness_sensor_setting", "get_color_temperature", "get_favorite_status",
        "get_motion_sensitivity", "get_motion_timer", "get_subscription_user_details", "get_thumbnail",
        "myshelf_content", "set_auto_rotation_status", "show_image", "update_purchasing_information",
    },
    TIER_4: _COMMON | _NEW_API | {
        "bl_auto_wall_pattern", "bl_image", "bl_marker", "buy_content", "current_app", "enabled_routine",
        "routine_available_app_list", "set_bl_adjustment", "start_auto_free_trial", "update_ambient_frame",
        "update_ambient_setting", "update_ambient_wallpaper", "update_routine", "update_template_config",
    },
    TIER_6: _COMMON | _NEW_API | {"get_available_slideshow_intervals", "get_myphoto_available_memory"},
}

# art API 6.0 no longer sends go_to_standby or wakeup, so power changes must be polled for
POWER_EVENT_TIERS = frozenset({TIER_2, TIER_4})


def art_api_tier(version: Optional[str]) -> Optional[str]:
    """the table for an art API version, by its major number, None if we have none for it"""
    try:
        major = int(str(version).split(".")[0])
    except ValueError:
        return None
    return {2: TIER_2, 4: TIER_4, 6: TIER_6}.get(major)


def request_supported(version: Optional[str], request: Optional[str]) -> bool:
    """False only when the TV's art API version is known and has no such request"""
    tier = art_api_tier(version)
    if tier is None or not request:
        return True
    return request in ART_REQUESTS[tier]


class ArtCapabilities:
    """
    What the TV's art app can do: the requests its art API version accepts, and the flags from
    get_device_info. Flags are None when not known (the TV did not report them).
    """

    def __init__(self, api_version: Optional[str], device_info: Optional[Dict[str, Any]] = None) -> None:
        self.api_version = api_version
        self.tier = art_api_tier(api_version)
        self.device_info = dict(device_info or {})

    @property
    def requests(self) -> Optional[FrozenSet[str]]:
        """the requests this TV accepts, None if its art API version is not one we have a table for"""
        return ART_REQUESTS.get(self.tier) if self.tier else None

    def supports(self, request: str) -> bool:
        """False when the TV is known not to accept the request, True otherwise (including unknown)"""
        return request_supported(self.api_version, request)

    @property
    def sends_power_events(self) -> Optional[bool]:
        """True if the art channel sends go_to_standby and wakeup, None if not known"""
        return self.tier in POWER_EVENT_TIERS if self.tier else None

    def _flag(self, name: str) -> Optional[bool]:
        value = self.device_info.get(name)
        if value is None:
            return None
        return str(value).lower() == "true"

    @property
    def brightness_sensor(self) -> Optional[bool]:
        return self._flag("support_brightness_sensor")

    @property
    def motion_sensor(self) -> Optional[bool]:
        return self._flag("support_motion_sensor")

    @property
    def color_tone(self) -> Optional[bool]:
        return self._flag("support_color_tone")

    @property
    def myshelf(self) -> Optional[bool]:
        return self._flag("support_myshelf")

    @property
    def art_effect(self) -> Optional[bool]:
        return self._flag("art_effect_support")

    def __repr__(self) -> str:
        return "ArtCapabilities(api_version={!r}, tier={!r})".format(self.api_version, self.tier)
