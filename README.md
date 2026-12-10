<p align="center">
    <img src="https://user-images.githubusercontent.com/5860071/47255992-611d9b00-d481-11e8-965d-d9816f254be2.png" width="300px" border="0" />
    <br/>
    <a href="https://pypi.org/project/samsungframetv/">
        <img src="https://img.shields.io/pypi/v/samsungframetv.svg?style=flat-square&label=PyPI" alt="Version">
    </a>
    Samsung Smart TV WS API wrapper
</p>

This project is a library for remote controlling Samsung televisions via a TCP/IP connection.

It currently supports modern (post-2016) TVs with Ethernet or Wi-Fi connectivity. They should be all models with TizenOs.

This fork is based on https://github.com/xchwarze/samsung-tv-ws-api work

Originally based on https://github.com/marysieek/samsung-tv-api work

## Install

This fork is intended to provide extended support for Frame TV's. From version 4.0.0 it is published on PyPI as `samsungframetv` (the `samsungtvws` name belongs to the original project):

```bash
pip install samsungframetv
```

With the optional extras:

```bash
pip install "samsungframetv[async,encrypted]"
```

Or install the latest code directly from git:

```bash
pip install git+https://github.com/NickWaterton/samsung-tv-ws-api.git
```

Or from a clone, in developer mode:

```bash
git clone https://github.com/NickWaterton/samsung-tv-ws-api.git
cd samsung-tv-ws-api
pip install --editable .
```

Release notes are in [CHANGELOG.md](CHANGELOG.md).

### Upgrading from samsungtvws

The package was renamed from `samsungtvws` to `samsungframetv` in version 4.0.0. The API is unchanged, so new code only needs the new import:

```python
from samsungframetv import SamsungTVWS
from samsungframetv.async_art import SamsungTVAsyncArt
```

If you have existing code (or an app you can't change) that does `import samsungtvws`, install the compatibility package as well. It maps every `samsungtvws` import onto `samsungframetv`:

```bash
pip uninstall samsungtvws
pip install samsungframetv-compat
```

Uninstall `samsungtvws` first, as both packages provide a `samsungtvws` module. The compatibility package will be kept for at least the 4.x releases.

### Install Original

The original project, which this fork is based on, is available as:

```bash
pip install "samsungtvws[async,encrypted]"
```

### Extras

`async` is required if you wish to use asynchronous I/O for all communications with the TV (`SamsungTVAsyncRest` and `SamsungTVWSAsyncRemote`)
`encrypted` is required if you wish to communicate with a TV which only support the v1 API (some J and K models) for sending commands (`SamsungTVEncryptedWSAsyncRemote` and `SamsungTVEncryptedWSAsyncAuthenticator`).

## Usage

### Basic

```python
import sys
import os
import logging
import wakeonlan

sys.path.append('../')

from samsungframetv import SamsungTVWS

# Increase debug level
logging.basicConfig(level=logging.INFO)

# Normal constructor
tv = SamsungTVWS('192.168.xxx.xxx')

# Autosave token to file
token_file = os.path.dirname(os.path.realpath(__file__)) + '/tv-token.txt'
tv = SamsungTVWS(host='192.168.xxx.xxx', port=8002, token_file=token_file)

# Toggle power
tv.shortcuts().power()

# Power On
wakeonlan.send_magic_packet('CC:6E:A4:xx:xx:xx')

# Open web in browser
tv.open_browser('https://duckduckgo.com/')

# View installed apps
apps = tv.app_list()
logging.info(apps)

# Open app (Spotify)
tv.run_app('3201606009684')

# Get app status (Spotify)
app = tv.rest_app_status('3201606009684')
logging.info(app)

# Open app (Spotify)
app = tv.rest_app_run('3201606009684')
logging.info(app)

# Close app (Spotify)
app = tv.rest_app_close('3201606009684')
logging.info(app)

# Install from official store (Spotify)
app = tv.rest_app_install('3201606009684')
logging.info(app)

# Get device info (device name, model, supported features..)
info = tv.rest_device_info()
logging.info(info)

```

### Art Mode

Art mode has been updated to support all Frame TV's including 2021/22/23 and 2024 models.
**NOTE:** The async library is more reliable/robust than the regular library, so I reccomend you use that if possible. See the `async_art` examples.

Older Frames (2017 and 2018, art API below 2, eg `0.97` or `1.07`) handle uploads and thumbnails differently. `upload()` sends the image in one binary websocket message, as the SmartThings app does, and `get_thumbnail()` reads thumbnails that arrive inline. This is chosen automatically from `get_api_version()`. `get_matte_list()` also accepts the 2018 reply format (`matte_types`). These paths are based on reports from 2017 and 2018 owners and have not been tested here, so please open an issue with debug logs if they don't work on your TV.

If the TV rejects the connection with `ms.channel.timeOut`, the library raises `ChannelTimeoutError` (a `ConnectionFailure`). This usually means the token is missing, or belongs to another TV, so use a separate token file for each TV.

With the sync `SamsungTVArt`, an art request waits up to 5 seconds in all for its reply (`art.ART_RESPONSE_TIMEOUT`), or for the connection `timeout` if that is longer, even if the TV sends other messages meanwhile or no `timeout` was set. If no reply arrives it raises `ArtRequestTimeoutError` (an `exceptions.ArtTimeoutError`, and also an `AssertionError` so older handlers still catch it, see "Errors" below). `upload()` waits up to 30 seconds (`timeout`) for the TV to confirm, and returns `None` if it doesn't. Thumbnail and upload transfer sockets give up after 10 seconds without data.

If you use and like this library for art mode, [Buy me a coffee](https://paypal.me/NWaterton).

#### Errors

Every error the library raises is an `exceptions.SamsungTVError`, so one `except` catches them all. `exceptions.TimeoutError` is now called `SamsungTVTimeoutError`, so it no longer hides Python's own `TimeoutError`; the old name still works.

An art request that gets no answer raises `ArtTimeoutError`, and `ArtUnavailableError` (a subclass) while the art service is paused. For now they are raised as `ArtRequestTimeoutError` and `ArtServiceUnavailableError`, which are also `AssertionError`s because these calls always raised one. 5.0 will drop the `AssertionError`. To get the 5.0 behaviour now, for new code or to check old code no longer relies on `AssertionError`, call `exceptions.set_strict_errors()` once at startup (it applies to the whole process):

```python
from samsungframetv import exceptions

exceptions.set_strict_errors()
try:
    await tv.get_current()
except exceptions.ArtTimeoutError:
    ...  # no answer, or the art service is paused (ArtUnavailableError)
except exceptions.ArtError as e:
    ...  # the TV refused the request, see the codes below
```

#### Art error codes

When the TV refuses an art request it sends an error code, which the library raises as an `ArtError` (a `ResponseError`, so existing handlers still work). The exception has `code` (the number), `error` (an `exceptions.ArtErrorCode`, or `None` for a number we don't know), `request` (the request name) and `request_id`, and its message explains the code. The codes come from the decompiled art app and are the same on art API 2.03, 4.3.4.0 and 6.0.

| Code | `ArtErrorCode`              | Raised as                         | Meaning                                                               |
| ---- | --------------------------- | --------------------------------- | --------------------------------------------------------------------- |
| -1   | `SYSTEM_FAIL`               | `ArtError`                        | the TV failed to carry out the request (catch-all)                    |
| -2   | `NO_PERMISSION`             | `ArtPermissionError`              | Frame terms and conditions not accepted on the TV (6.0 only)          |
| -3   | `NO_MEMORY`                 | `ArtError`                        | defined but not sent                                                  |
| -4   | `FILE_NOT_FOUND`            | `ArtError`                        | defined but not sent                                                  |
| -5   | `DB_ERROR`                  | `ArtError`                        | the TV could not read its art database                                |
| -6   | `REQUEST_PARSE_FAIL`        | `ArtInvalidRequestError`          | request could not be read, or a required field is missing             |
| -7   | `INVALID_PARAMETER`         | `ArtInvalidRequestError`          | a value is not valid, eg unknown `content_id` or `matte_id`           |
| -8   | `SSO_REQUIRED`              | `ArtPermissionError`              | sign in to a Samsung account on the TV (subscription requests)        |
| -9   | `NOT_SUPPORTED_API`         | `ArtNotSupportedError`            | unknown request (2.03 and older only)                                 |
| -10  | `TEMPORARILY_UNAVAILABLE`   | `ArtTemporarilyUnavailableError`  | the art app is busy or not ready yet, try again shortly               |
| -11  | `INSUFFICIENT_SPACE`        | `ArtStorageFullError`             | My Photos storage is full                                             |
| -12  | `CHECKOUT_IN_PROGRESS`      | `ArtTemporarilyUnavailableError`  | a purchase or subscription change is in progress                      |
| -13  | `PREVIEW_NOT_STARTED`       | `ArtError`                        | defined but not sent                                                  |
| -14  | `INSUFFICIENT_SYSTEM_SPACE` | `ArtStorageFullError`             | the TV's system storage is full (2022 and later)                      |

2022 and later Frames never send -9: they don't answer a request they don't know, so it raises `ArtRequestTimeoutError` instead.

```python
from samsungframetv import exceptions

try:
    await art.change_matte('MY_F0003', 'modern_apricot')
except exceptions.ArtInvalidRequestError as e:
    print('bad matte or content id:', e.code, e.error)
except exceptions.ArtTemporarilyUnavailableError:
    print('art app busy, try again')
```

TVs that support art mode (such as The Frame) can be controlled as follows:

```python
import sys
import logging

sys.path.append('../')

from samsungframetv import SamsungTVWS

# Increase debug level
logging.basicConfig(level=logging.INFO)

# Normal constructor
tv = SamsungTVWS('192.168.xxx.xxx')

# Is art mode supported?
info = tv.art().supported()
logging.info(info)

# List the art available on the device
info = tv.art().available()
logging.info(info)

# Retrieve information about the currently selected art
info = tv.art().get_current()
logging.info(info)

# Retrieve a thumbnail for a specific piece of art. Returns a JPEG.
thumbnail = tv.art().get_thumbnail('SAM-F0206')

# Set a piece of art
tv.art().select_image('SAM-F0206')

# Set a piece of art, but don't immediately show it if not in art mode
tv.art().select_image('SAM-F0201', show=False)

# Determine whether the TV is currently in art mode
info = tv.art().get_artmode()
logging.info(info)

# Switch art mode on or off, True when the TV reported the new mode
# (art API 6.0 ignores this while the TV boots, so False can mean try again)
tv.art().set_artmode(True)
tv.art().set_artmode(False, ip_control=ipc)   # optional paired SamsungTVIPControl, used if the art channel did not switch

# Upload a picture
file = open('test.png', 'rb')
data = file.read()
tv.art().upload(data)

# If uploading a JPEG
tv.art().upload(data, file_type='JPEG')

# To set the matte to modern and apricot color
tv.art().upload(data, matte='modern_apricot')

# Compare matte ids with helper.same_matte(), art API 6.0 sends upper case ids (eg 'SHADOWBOX_POLAR') or ''
# for Art Store items. helper.split_matte_id('SHADOWBOX_POLAR') gives ('shadowbox', 'polar')
from samsungframetv import helper
helper.same_matte(tv.art().get_current()['matte_id'], 'shadowbox_polar')

# Delete an uploaded item
tv.art().delete('MY-F0020')

# Delete multiple uploaded items
tv.art().delete_list(['MY-F0020', 'MY-F0021'])

# List available photo filters
# on art API 6.0 the filter_id values are capitalised and case sensitive:
# None, Aqua, ArtDeco, Ink, Wash, Pastel, Feuve (Samsung's own spelling)
info = tv.art().get_photo_filter_list()
logging.info(info)

# Apply a filter to a specific piece of art
tv.art().set_photo_filter('SAM-F0206', 'Ink')

# Download the preview thumbnails (.webp) for photo filters, keyed by '<filter_id>.webp'
thumbs = tv.art().get_photo_filter_thumbnail_list(['Ink', 'Wash'])
logging.info(list(thumbs.keys()))   # ['Ink.webp', 'Wash.webp']

# Reset the art-mode brightness to its default (returns the brightness after the reset)
tv.art().reset_brightness()

# Get and set the art-mode picture mode (art API 4.3.4.0 and 6.0, not the 2021's 2.03)
# The value is an integer: 0 = Art, 1 = Photo
mode = tv.art().get_art_picture_mode()
tv.art().set_art_picture_mode(1)   # Photo

# List the current matte of each artwork in a category (art API 4.3.4.0 and 6.0, not the 2021's 2.03)
# category 'MY-C0002' is my pictures, 'MY-C0004' is favourites
mattes = tv.art().get_content_matte_list('MY-C0002')
logging.info(mattes)   # [{'content_id': 'MY-F0001', 'matte_id': 'shadowbox_polar', 'portrait_matte_id': 'none'}, ...]

# The slideshow intervals the TV offers, in minutes (art API 6.0 only)
intervals = tv.art().get_available_slideshow_intervals()
logging.info(intervals)   # eg ['3', '15', '60', '720', '1440', '10080']

# How much room is left for uploaded photos (art API 6.0 only)
mem = tv.art().get_myphoto_available_memory()
logging.info(mem)   # {'available_memory_byte': 123456789, 'is_system_memory_insufficient': False}
```

### Power State and IP Control

`get_power_state()` returns one of `off`, `standby`, `tv`, `art`, or `on` (on, but art mode could not be determined). It combines the REST api, the art channel and, if you have paired it, Samsung IP Control.

IP Control (JSON-RPC on port 1516, 1515 on pre 2020 TV's) is the most reliable source of power state, and can also switch inputs and power the TV on and off without SmartThings. Enable it on the TV in *Settings > General > Network > Expert Settings > IP Remote*. Pairing only works when the TV is on and **not** in art mode, press Allow on the TV.

```python
from samsungframetv import SamsungTVWS
from samsungframetv.ipcontrol import SamsungTVIPControl

ipc = SamsungTVIPControl('192.168.xxx.xxx', token_file='ipcontrol_token.txt')
if not ipc.token:
    ipc.pair()                      # press Allow on the TV

tv = SamsungTVWS('192.168.xxx.xxx')
print(tv.art().get_power_state(ipc))   # eg 'art'
ipc.set_input_source('HDMI2')       # only works when watching TV, not in art mode
```

For asyncio use `SamsungTVAsyncIPControl` with `SamsungTVAsyncArt.get_power_state()`.

Notes from testing 2021 and 2022 Frames: in standby the 2022 still answers IP Control with `powerOff` but keeps reporting art mode on, the 2021 refuses the connection. The 2021 also refuses IP Control after waking, for up to a minute, and for as long as it stays on if it woke straight into art mode (until its next wake into TV mode), so when IP Control refuses but REST says the TV is on, `get_power_state()` asks the art channel instead of reporting standby. `SamsungTVIPControl.read_power_state()` returns the state and whether it was only a guess from a refused connection. 2025 Frames report REST `PowerState: standby` while in art mode, `in_artmode()` and `get_power_state()` allow for this.

`SamsungTVAsyncArt.art_mode` is the last art mode the art channel reported, `None` when not known (eg after the connection closes). Treat it as a hint: 2022 Frames on art API 6.0 send no `go_to_standby` or `wakeup` event, and say art mode is on while in standby. `get_power_state()` and `in_artmode()` correct it when REST or IP Control say the TV is in standby, and `in_artmode()` takes an optional `SamsungTVAsyncIPControl` like `get_power_state()`.

[docs/power-state.md](docs/power-state.md) explains how the sources are combined, and the TV quirks behind each step.

#### Watching the power state (async)

`SamsungTVAsyncArt.watch_power_state(callback, ip_control=None, confirm=2, trust_events=True)` calls `callback(new_state, old_state)` whenever `get_power_state()` changes, with the same states as above. The first call has `old_state` `None`. It runs in the background until you call `stop_watching()` or `close()`, and `art.power_state` holds the last state it reported.

Some TVs send no standby or wake events (art API 6.0, 2025 models), so it checks every 2 seconds for a minute after a change, then every 30 seconds (`async_art.WATCH_FAST_INTERVAL`, `WATCH_FAST_PERIOD`, `WATCH_SLOW_INTERVAL`). An art event (`art_mode_changed`, `go_to_standby`, `wakeup`) triggers a check straight away, so on TVs that send them changes show up at once. A new state is only reported once `confirm` checks in a row agree, so the brief in-between states while the TV wakes or goes to standby are skipped. With `trust_events`, a state that agrees with the art event that triggered the check is reported at once: `go_to_standby` and standby, `art_mode_changed` on and art, and `wakeup` with any on state when `ip_control` is given. `art_mode_changed` off still waits for `confirm`, because art API 6.0 also sends it on the way to standby. A check that takes more than 10 seconds is skipped (`get_power_state()` itself says `off` when the TV can't be reached).

```python
art = SamsungTVAsyncArt('192.168.xxx.xxx', port=8002, token_file='token_tv1.txt')
art.auto_reconnect = True   # keep listening for art events across standby

def changed(new, old):
    print('TV is now', new, 'was', old)

art.watch_power_state(changed, ip_control=ipc)   # ipc is optional, see above
```

### Pairing and connection problems

On port 8002 the TV gives each app a token the first time it connects, after you press Allow on the TV. The token is saved in `token_file`, so use a separate token file for each TV.

Some models (for example 2017 and 2024 Frames) don't show the Allow prompt for the art channel. `pair()` opens the remote control channel instead, which shows it on every model. It works on any of the connection classes:

```python
tv = SamsungTVWS('192.168.xxx.xxx', port=8002, token_file='token_tv1.txt')
token = tv.art().pair()          # press Allow on the TV

art = SamsungTVAsyncArt('192.168.xxx.xxx', port=8002, token_file='token_tv1.txt')
token = await art.pair(timeout=120)
```

If there is already a token, `pair()` checks it first and only asks again if the TV no longer accepts it. TV's can forget tokens after a long power off (issue #30). `pair(force=True)` always asks again.

- `ChannelTimeoutError` (`ms.channel.timeOut`): the TV didn't accept the token. It is missing, belongs to another TV, or Allow wasn't pressed in time. Run `pair()`.
- `UnauthorizedError` (`ms.channel.unauthorized`): the TV refused the app. Check *Settings > General > External Device Manager > Device Connection Manager*: set *Access Notification* to ask, and remove the app from the *Device List* if it was denied, then run `pair(force=True)`.
- Holding `KEY_POWER` doesn't power off 2025 Frames, they treat it as a short press (issue #29). Use IP Control `power_off()` instead.

### Async

Examples are available in the examples folder: `async_remote.py`, `async_rest.py`
Frame TV art examples are available in `async_art.py`, `async_art_slideshow_anything.py`, `async_art_update_from_directry.py`

#### Timeouts and recovery (async)

- Creating `SamsungTVAsyncArt` makes no network calls, so it never blocks the event loop. On a 2024 or newer TV with no token, the first `open()` gets one on the remote control channel (press Allow on the TV), which the constructor used to do with blocking calls.
- Opening a connection gives up after `timeout` seconds (10 if not set), or 60 seconds when there is no token yet, so there is time to press Allow on the TV. A TV that accepts the connection and never answers raises `ConnectionFailure` instead of hanging.
- If the TV drops the connection (common soon after standby), the next command reconnects once, resumes listening with the same callback, and resends.
- An exception in your callback is logged, and the listener keeps running.
- Set `auto_reconnect = True` on an async connection (remote or art) to have the listener come back by itself when the TV drops the connection, without waiting for your next command. It retries in the background after 2 seconds, doubling the wait up to 60 seconds, until it works or you call `close()`, and resumes listening with the same callback. The art client also asks for the art mode again, since events may have been missed. It is off by default.
- Set `connection_state_callback` to a function (or coroutine function) to be told `"connected"` or `"disconnected"` when listening starts, the TV drops the connection, or `auto_reconnect` gets it back. The websockets library already pings the TV every 20 seconds, so a dead connection is noticed within about 40 seconds.

```python
art = SamsungTVAsyncArt('192.168.xxx.xxx', port=8002, token_file='token_tv1.txt')
art.auto_reconnect = True
art.connection_state_callback = lambda state: print('art channel', state)
await art.start_listening()
```
- Art requests wait up to 5 seconds for the TV to answer (`async_art.ART_RESPONSE_TIMEOUT`), and are sent without the remote's key press delay. A TV with another client on the art channel, such as openHAB or Home Assistant, can take more than 2 seconds to answer content requests.
- `upload()` waits up to 30 seconds (`timeout`) for the TV to confirm the upload, and returns `None` if it doesn't. The TV may still add the image later. Its confirmation is then matched to that upload, not taken as the answer to the next one, so the next upload gets the right `content_id` (issues #10 and #27). Check `available()` before uploading the same file again.
- The art service can stop answering while the TV is otherwise fine (seen on 2022 Frames). After 3 art requests in a row get no answer, `SamsungTVAsyncArt` closes the connection, and for the next 30 seconds art requests raise `ArtServiceUnavailableError` straight away instead of waiting. If the TV still doesn't answer after that, the pause doubles each time, up to 4 minutes. An art request that gets no answer raises `ArtRequestTimeoutError`, and `ArtServiceUnavailableError` is a subclass of it. Both are also `AssertionError`s (what these calls raised before), so existing `except AssertionError` handlers still catch them, but new code should catch `exceptions.ArtTimeoutError` (and `ArtUnavailableError` for the paused case), see "Errors".

```python
from samsungframetv.exceptions import ArtServiceUnavailableError

if not tv.art_service_available:
    print('art service is not answering')
tv.reset_art_service()   # eg when you know the TV has just been turned on
```

### Encrypted API

Examples are available in the examples folder: `encrypted_authenticator.py`, `encrypted_remote.py`

## Supported TVs

List of support TV models. https://developer.samsung.com/smarttv/develop/extension-libraries/smart-view-sdk/supported-device/supported-tvs.html

```
2024 : LS03D
2022/23 : LS03B/C
2021 : LS03A
2017 : M5500 and above
2016 : K4300, K5300 and above
2015 : J5500 and above (except J6203)
2014 : H4500, H5500 and above (except H6003/H6103/H6153/H6201/H6203)
Supported TV models may vary by region.
```

For complete list https://developer.samsung.com/smarttv/develop/specifications/tv-model-groups.html

### Art mode by model

Samsung changes the art API between model years and firmware, and I only own a 2021 and a 2022 Frame. This is what is known:

| Model | Status |
|---|---|
| 2017 Frame (LS003) | Art API 1.07. Upload and thumbnails use the older single binary message, chosen automatically. Based on owner reports, not tested here. |
| 2018 Frame (LS03N) | Art API 0.97. Confirmed working by an owner (issue #35): inline thumbnails, `upload()`, `delete_list()` and `get_matte_list()`. The matte list comes as combined ids like `shadowbox_polar`, which `get_matte_list()` splits into types and colours. REST info has no `PowerState`, which is taken as on. `get_device_info` and `get_photo_filter_list` return error -9. With art mode off the art channel does not answer at all, so art requests time out. |
| 2019 and 2020 Frames | No reports yet. |
| 2021 Frame (LS03A) | Art API 2.03. Tested here. Has no `get_artmode_settings` request (it arrived in art API 4.3.4.0) but has one request per setting, which `get_artmode_settings()` uses instead. `get_thumbnail()` works for your own photos (`MY_...`), but many Art Store items (`SAM-...`) get no thumbnail, see the note on thumbnails below the table. |
| 2022 Frame (LS03B) | Art API 4.3.4.0, and 6.0.0.0 after a firmware update in November 2026. Tested here with both. `get_thumbnail` was replaced by `get_thumbnail_list` in 4.3.4.0, which `get_thumbnail()` uses automatically. The art service can stop answering, see "Timeouts and recovery". On 6.0 the TV sends no standby or wake events and reports art mode on while in standby, see "Power State and IP Control". `upload()`, `delete()` and `change_matte()` tested on 6.0; `change_matte()` takes upper or lower case. It also sends upper case matte ids for Art Store items (eg `SHADOWBOX_POLAR`, or an empty string), and 0 for the width and height of many, while your own photos and `get_matte_list()` stay lower case. |
| 2023 and 2024 Frames (LS03C, LS03D) | Reported working by users. 2024 models pair on the remote channel first. |
| 2025 Frame (LS03F) | Reports REST `PowerState: standby` in art mode, which `in_artmode()` and `get_power_state()` allow for (issue #33). Long press of `KEY_POWER` does not power off (issue #29), use IP Control `power_off()`. Not tested here. |
| Other TVs with art mode (eg S95H) | Report `FrameTVSupport: false`, so `supported()` asks the art channel instead (issue #34). Not tested here. |

Art Store thumbnails: for some Art Store items (`SAM-...`) the TV accepts the thumbnail request and then closes the transfer socket without sending anything, even for the art on screen. The cause is the TV's thumbnail cache: the decompiled 2021 art app sends the small thumbnail file named in its catalog without checking the file is there, and those files live in a download cache the TV clears by itself. So which items fail changes over time: on our 2021 Frame 91 of 110 store items failed in December 2026 and 50 had changed result since October, while the 2022 Frame failed only 1 of 76 (an 8K image). The catalog database does not show which files are cached, so the library can't know beforehand. Treat it as "not on the TV right now", not as an error to retry. On art API 2.03 (2021) `get_thumbnail_list` fails for every item, so `get_thumbnail_list()` asks for each thumbnail with `get_thumbnail` there. When you ask for several items, `get_thumbnail()` and `get_thumbnail_list()` return the thumbnails that arrived and log the missing ones. When none arrive, or you asked for one item, they raise `exceptions.ThumbnailUnavailableError`, which is also an `asyncio.IncompleteReadError` (what they raised before), so skip the item or show a placeholder.

The slideshow request was called `auto_rotation` up to art API 2.03 and renamed `slideshow` in 4.3.4.0. `get_slideshow_status()` and `get_auto_rotation_status()` (and the `set_` calls) are the same, and send whichever name the TV answers.

### Art API versions and capabilities

`samsungframetv/capabilities.py` lists which art requests each art API version accepts, taken from the decompiled art app of a 2021 Frame (2.03) and a 2022 Frame (4.3.4.0, and 6.0 after its November 2026 firmware update). The main differences:

- 2.03 asks for each setting on its own (`get_brightness`, `get_color_temperature`, `get_motion_timer`, ...), calls the slideshow `auto_rotation`, and uses `get_api_version`, `get_thumbnail` and `delete_image`.
- 4.3.4.0 and 6.0 use `get_artmode_settings`, `slideshow`, `api_version` and `get_thumbnail_list`, and add `get/set_art_picture_mode`, list uploads and `tv_information`.
- 6.0 adds `get_available_slideshow_intervals` and `get_myphoto_available_memory`, and drops `buy_content`, the free trial and the ambient and routine requests. It also stops sending `go_to_standby` and `wakeup`.

A 2021 Frame answers a request it doesn't know with error -9, but 2022 and later Frames don't answer at all, so the request times out. Once the art API version is known (after `get_api_version()`, which the library calls when it needs to), a request that version doesn't have raises `ArtNotSupportedError` straight away, without being sent. Set `art.check_capabilities = False` to send it anyway. Versions with no table (0.97 and 1.07 on 2017 and 2018 Frames, or a future version) are not checked.

[docs/support-matrix.md](docs/support-matrix.md) lists every art request with the methods that send it and the art API versions that accept it.

`get_capabilities()` returns an `ArtCapabilities` for the TV: `tier`, `requests`, `supports(request)`, `sends_power_events`, and the `get_device_info` flags (`brightness_sensor`, `motion_sensor`, `color_tone`, `myshelf`, `art_effect`, each `None` if the TV doesn't say).

```python
caps = await art.get_capabilities()
if caps.supports('get_art_picture_mode'):
    print(await art.get_art_picture_mode())
if not caps.sends_power_events:
    print('this TV sends no standby events, poll get_power_state()')
```

### Help with a model I don't own

If your TV is not listed as tested, or something doesn't work, please run the diagnose tool with the TV on and send the report in an issue:

```bash
python -m samsungframetv.diagnose 192.168.xxx.xxx --ipcontrol
```

It only reads from the TV (no uploads, deletes or setting changes), prints a summary, and saves `diagnose_<model>.json`. MAC and ip addresses, device ids and tokens are removed from the report, but have a look before you post it. Leave out `--ipcontrol` if you have not enabled IP Remote. Use `-t` to give your usual token file, otherwise you may have to press Allow on the TV again.

If uploads are a problem, add `--upload some_picture.jpg`. It uploads that picture, records how the TV answers, and deletes it again.

If art mode or standby is not detected right, add `--watch 60` and turn the TV off and on with the remote while it listens. The report then lists the events the TV sent by itself (eg `go_to_standby`, `art_mode_changed`).

Reports are saved in `tests/fixtures/devices/`, and the tests replay them, so a change that would break your model is caught before release. `tests/faketv.py` also serves them from a fake TV over real sockets (art websocket, REST and the thumbnail and upload transfer sockets), so connection drops, reconnects, events and transfers are tested against the replies your TV actually sent.

## License

LGPL-3.0
