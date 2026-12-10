"""Per art API version request tables, and failing at once on requests the TV does not have."""

from typing import Any, Dict
from unittest.mock import AsyncMock, Mock, patch

import pytest

from samsungframetv import capabilities, exceptions
from samsungframetv.art import SamsungTVArt
from samsungframetv.async_art import SamsungTVAsyncArt
from samsungframetv.capabilities import TIER_2, TIER_4, TIER_6, ArtCapabilities

# from the decompiled art apps (request, 2.03, 4.3.4.0, 6.0), checked against capabilities.ART_REQUESTS
DECOMPILED = """
api_version                        no    yes      yes
bl_auto_wall_pattern               no    yes      no
bl_image                           no    yes      no
bl_marker                          no    yes      no
buy_content                        yes   yes      no
cancel_image_list                  no    yes      yes
change_favorite                    yes   yes      yes
change_matte                       yes   yes      yes
current_app                        no    yes      no
delete_image                       yes   no       no
delete_image_list                  yes   yes      yes
enabled_routine                    no    yes      no
get_api_version                    yes   no       no
get_art_picture_mode               no    yes      yes
get_artmode_settings               no    yes      yes
get_artmode_status                 yes   yes      yes
get_auto_rotation_status           yes   no       no
get_available_slideshow_intervals  no    no       yes
get_brightness                     yes   no       no
get_brightness_sensor_setting      yes   no       no
get_color_temperature              yes   no       no
get_content_list                   yes   yes      yes
get_content_matte_list             yes   yes      yes
get_current_artwork                yes   yes      yes
get_current_rotation               yes   yes      yes
get_device_info                    yes   yes      yes
get_favorite_status                yes   no       no
get_matte_list                     yes   yes      yes
get_motion_sensitivity             yes   no       no
get_motion_timer                   yes   no       no
get_myphoto_available_memory       no    no       yes
get_photo_filter_list              yes   yes      yes
get_photo_filter_thumbnail_list    yes   yes      yes
get_slideshow_status               no    yes      yes
get_sso_login_status               yes   yes      yes
get_subscription_list              yes   yes      yes
get_subscription_user_details      yes   no       no
get_subscription_user_list         no    yes      yes
get_thumbnail                      yes   no       no
get_thumbnail_list                 yes   yes      yes
myshelf_content                    yes   no       no
preview_image                      yes   yes      yes
reset_brightness                   yes   yes      yes
routine_available_app_list         no    yes      no
select_image                       yes   yes      yes
send_image                         yes   yes      yes
send_image_list                    no    yes      yes
send_image_list_with_launch        no    yes      yes
set_art_picture_mode               no    yes      yes
set_artmode_status                 yes   yes      yes
set_auto_rotation_status           yes   no       no
set_bl_adjustment                  no    yes      no
set_brightness                     yes   yes      yes
set_brightness_sensor_setting      yes   yes      yes
set_color_temperature              yes   yes      yes
set_motion_sensitivity             yes   yes      yes
set_motion_timer                   yes   yes      yes
set_photo_filter                   yes   yes      yes
set_slideshow_status               no    yes      yes
show_image                         yes   no       no
start_auto_free_trial              no    yes      no
start_preview                      no    yes      yes
stop_preview                       yes   yes      yes
subscribe                          yes   yes      yes
tv_information                     no    yes      yes
unsubscribe                        yes   yes      yes
update_ambient_frame               no    yes      no
update_ambient_setting             no    yes      no
update_ambient_wallpaper           no    yes      no
update_purchasing_information      yes   no       no
update_routine                     no    yes      no
update_template_config             no    yes      no
"""


def test_tables_match_the_decompiled_apps() -> None:
    expected: Dict[str, set] = {TIER_2: set(), TIER_4: set(), TIER_6: set()}
    for line in DECOMPILED.strip().splitlines():
        request, *flags = line.split()
        for tier, flag in zip((TIER_2, TIER_4, TIER_6), flags, strict=True):
            if flag == "yes":
                expected[tier].add(request)
    assert {tier: set(requests) for tier, requests in capabilities.ART_REQUESTS.items()} == expected


@pytest.mark.parametrize(
    "version, tier",
    [("2.03", TIER_2), ("4.3.4.0", TIER_4), ("6.0.0.0", TIER_6), ("0.97", None), ("1.07", None),
     ("5.0", None), ("7.0", None), (None, None), ("", None)],
)
def test_tier_from_version(version: Any, tier: Any) -> None:
    assert capabilities.art_api_tier(version) == tier


def test_unknown_versions_are_not_checked() -> None:
    assert capabilities.request_supported("0.97", "anything")
    assert capabilities.request_supported(None, "get_artmode_settings")
    assert not capabilities.request_supported("2.03", "get_artmode_settings")
    assert not capabilities.request_supported("6.0.0.0", "get_brightness")


def test_capabilities_object() -> None:
    caps = ArtCapabilities("6.0.0.0", {"support_motion_sensor": "TRUE", "support_myshelf": "FALSE"})
    assert caps.tier == TIER_6
    assert caps.supports("get_myphoto_available_memory")
    assert not caps.supports("get_api_version")
    assert caps.sends_power_events is False
    assert caps.motion_sensor is True
    assert caps.myshelf is False
    assert caps.art_effect is None
    assert ArtCapabilities("2.03").sends_power_events is True
    assert ArtCapabilities("0.97").sends_power_events is None
    assert ArtCapabilities("0.97").requests is None


def async_tv(version: Any) -> SamsungTVAsyncArt:
    with patch.object(SamsungTVAsyncArt, "get_token"):
        tv = SamsungTVAsyncArt("127.0.0.1")
    tv._api_version = version
    tv.start_listening = AsyncMock(return_value=True)  # type: ignore[method-assign]
    tv.send_command = AsyncMock()  # type: ignore[method-assign]
    return tv


@pytest.mark.asyncio
async def test_async_unsupported_request_is_not_sent() -> None:
    tv = async_tv("6.0.0.0")
    with pytest.raises(exceptions.ArtNotSupportedError, match="get_brightness request on art API 6.0.0.0"):
        await tv._send_art_request({"request": "get_brightness"})
    tv.send_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_async_check_can_be_turned_off() -> None:
    tv = async_tv("6.0.0.0")
    tv.check_capabilities = False
    tv.wait_for_response = AsyncMock(return_value={"value": "5"})  # type: ignore[method-assign]
    assert await tv._send_art_request({"request": "get_brightness"}) == {"value": "5"}
    tv.send_command.assert_awaited_once()


@pytest.mark.asyncio
async def test_async_slideshow_name_falls_back_without_waiting() -> None:
    """2.03 has no slideshow request, the old name is tried straight away instead of after a timeout"""
    tv = async_tv("2.03")
    tv._slideshow_name = "slideshow"
    tv.wait_for_response = AsyncMock(return_value={"value": "off"})  # type: ignore[method-assign]
    assert await tv.get_slideshow_status() == {"value": "off"}
    sent = [c.args[0].params["data"] for c in tv.send_command.await_args_list]
    assert len(sent) == 1 and "get_auto_rotation_status" in sent[0]


@pytest.mark.asyncio
async def test_async_get_capabilities_reads_once() -> None:
    tv = async_tv(None)
    replies = {"api_version": {"version": "2.03"}, "get_device_info": {"support_myshelf": "TRUE"}}
    tv._send_art_request = AsyncMock(side_effect=lambda data, **kwargs: replies[data["request"]])  # type: ignore[method-assign]
    caps = await tv.get_capabilities()
    assert caps.tier == TIER_2 and caps.myshelf is True
    assert await tv.get_capabilities() is caps
    assert [c.args[0]["request"] for c in tv._send_art_request.await_args_list] == ["api_version", "get_device_info"]


@pytest.mark.asyncio
async def test_async_get_capabilities_without_device_info() -> None:
    """2017/2018 Frames have no get_device_info"""
    tv = async_tv("0.97")
    tv._send_art_request = AsyncMock(  # type: ignore[method-assign]
        side_effect=exceptions.art_error(-9, "get_device_info")
    )
    caps = await tv.get_capabilities()
    assert caps.tier is None and caps.device_info == {}


def test_sync_unsupported_request_is_not_sent() -> None:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    tv._api_version = "4.3.4.0"
    tv.send_command = Mock()  # type: ignore[method-assign]
    with pytest.raises(exceptions.ArtNotSupportedError):
        tv._send_art_request({"request": "get_thumbnail"})
    tv.send_command.assert_not_called()


def test_sync_get_capabilities() -> None:
    tv = SamsungTVArt("127.0.0.1", port=8002, token="token")
    tv._api_version = "6.0.0.0"
    tv._send_art_request = Mock(return_value={"art_effect_support": "FALSE"})  # type: ignore[method-assign]
    caps = tv.get_capabilities()
    assert caps.tier == TIER_6 and caps.art_effect is False
