# Store the version here so:
# 1) we don't load dependencies by storing it in __init__.py
# 2) we can import it in setup.py for the same reason
# 3) we can import it into your module module

# version 3.0.0 N Waterton Dec 2025 - added version number.
# version 3.0.1 N Waterton 16th Jan 2025 added async_art_remove_mats.py example, fixed art_remove_mats.py
# version 3.0.2 N Waterton 11th March 2025 - changed image compare function in async_update_from_directory.py, updated README and setup.py
# version 3.0.3 N Waterton 24th March 2025 added asyncio.Lock to '_get_device_info' in async_art.py updated web_interface to fully async.
# version 3.0.4 N Waterton 8th December 2025 added set_brightness_sensor_setting(), set_motion_timer(), set_motion_sensitivity() and is_true(), cleaned up set_artmode() input
# version 3.0.5 N Waterton 8th December 2025 rewrote async_art_remove_mats.py to support portait mat, fixed depreciation warnings, reworked upload logic, and added URL support (for upload)

# version 4.0.0 N Waterton October 2026 - renamed to samsungframetv (samsungtvws clashed with upstream on PyPI), IP Control and
#               get_power_state(), async timeouts, reconnect and art service back off, 2017/2018 Frame support, Python 3.10+

# version 4.1.0 N Waterton October 2026 - diagnose tool, pair(), get_thumbnail() falls back to get_thumbnail_list() on 2022+ Frames,
#               art requests sent without the key press delay and wait up to 5s for a reply, wait 1s before connecting a secured transfer socket

# version 4.1.1 N Waterton October 2026 - get/set_slideshow_status and get/set_auto_rotation_status work on both art API names,
#               get_brightness() and get_color_temperature() pick the request from the art API version,
#               get_thumbnail() uses get_thumbnail_list straight away on art API 4+,
#               get_artmode_settings() built from the single setting requests on art API 2.03

# version 4.1.2 N Waterton October 2026 - diagnose --upload, upload() accepts windows paths, matches image_added to its upload
#               so a late reply is not taken for the next upload (issues #10, #27), async upload() waits 30s,
#               diagnose tests the thumbnail of a user photo (the 2021 Frame sends none for Art Store items)

# version 4.1.3 N Waterton October 2026 - get_thumbnail() and get_thumbnail_list() raise ThumbnailUnavailableError when the TV
#               sends no thumbnail (some Art Store items), art requests with no answer raise ArtRequestTimeoutError
#               (still an AssertionError) instead of a bare assert

# version 4.1.4 N Waterton October 2026 - 2018 Frame (issue #35): get_matte_list() reads the art API 0.97 'matte_list' reply,
#               in_artmode() and on() take a missing REST PowerState as on, diagnose shows error -9 as not supported

# version 4.2.0 N Waterton November 2026 - 2022 Frame on art API 6.0: art_mode follows the power state (no go_to_standby
#               event), in_artmode() takes ip_control, set_artmode() returns True/False and accepts art_mode_changed
#               (2021 sends no reply to 'on'), helper.split_matte_id()/same_matte() for upper case matte ids,
#               helper.parse_json_string() for '' and HTML entities, diagnose redacts the transfer key and has --watch

# version 4.3.0 N Waterton December 2026 - art API 6.0 command completeness: get_content_matte_list() lists the per-content
#               default mattes for a category, get_art_picture_mode()/set_art_picture_mode() and reset_brightness()
#               (art API 4.3.4.0 and 6.0), get_available_slideshow_intervals() and get_myphoto_available_memory() (6.0 only),
#               get_photo_filter_thumbnail_list() downloads the photo filter previews (photo filter ids are case sensitive,
#               eg 'Ink', 'Wash')

# version 4.4.0 N Waterton December 2026 - reliability: SamsungTVAsyncArt() no longer makes blocking REST and websocket calls in
#               its constructor (the 2024+ token check runs in open()), sync art requests have an overall deadline and
#               upload() takes a timeout, opt-in auto_reconnect and connection_state_callback on the async clients,
#               TV error codes decoded into ArtError subclasses (exceptions.ArtErrorCode), watch_power_state() on the
#               async art client, art API capability tables (capabilities.py, get_capabilities(), unsupported requests
#               raise ArtNotSupportedError without being sent), get_power_state() asks the art channel when IP Control
#               refuses but REST says on (2021 after waking), clientConnect/clientDisconnect ignored before ms.channel.ready
#               watch_power_state(trust_events=True) reports a state at once when it agrees with the TV's event,
#               exceptions.SamsungTVError base class, exceptions.TimeoutError renamed SamsungTVTimeoutError (old name kept),
#               ArtTimeoutError/ArtUnavailableError and exceptions.set_strict_errors() (no AssertionError, as 5.0 will be),
#               sync thumbnail reads no longer spin when the TV closes the socket part way, sync upload uses sendall(),
#               transfer sockets always closed, art requests shared between the sync and async clients (art_commands.py),
#               get_thumbnail_list() fetches one by one on art API 2.03 (which fails every get_thumbnail_list),
#               docs/support-matrix.md, docs/power-state.md, CHANGELOG.md, a fake TV for the tests (tests/faketv.py)

__version__ = '4.4.0'