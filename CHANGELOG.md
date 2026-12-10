# Changelog

Releases of `samsungframetv` and `samsungframetv-compat` (always released together, with the same version).
Each release is also tagged on GitHub. `samsungframetv/version.py` keeps the same notes in short form.

## 4.4.0 (2026-12-10)

Reliability work, see `docs/power-state.md` for how the power state is worked out.

- `SamsungTVAsyncArt()` no longer makes blocking REST and websocket calls in its constructor. The 2024+ token check runs in `open()` instead (#66).
- Sync art requests have an overall deadline (`art.ART_RESPONSE_TIMEOUT`), `upload()` takes a `timeout`, and thumbnail and upload transfer sockets time out (#67).
- Opt-in `auto_reconnect` and `connection_state_callback` on the async clients, so the art channel keeps listening across standby (#68).
- TV error codes decoded: `exceptions.ArtErrorCode` and `ArtError` subclasses with `code`, `error`, `request` and `request_id` (#69).
- `SamsungTVAsyncArt.watch_power_state()` reports power state changes, polling on TVs that send no standby or wake events (#70).
- Art API capability tables (`samsungframetv/capabilities.py`, `get_capabilities()`). Requests the TV's art API doesn't have raise `ArtNotSupportedError` without being sent (#71).
- `get_power_state()` asks the art channel when IP Control refuses but REST says the TV is on (a 2021 Frame after waking). A slow watch check is skipped instead of read as off. `clientConnect` and `clientDisconnect` before `ms.channel.ready` are ignored (#72).
- `watch_power_state(trust_events=True)`: a state that agrees with the TV's own event (`go_to_standby`, `art_mode_changed` on, `wakeup` with IP Control) is reported at once instead of after `confirm` checks (#74).
- `exceptions.SamsungTVError` is the base of every library error. `exceptions.TimeoutError` is renamed `SamsungTVTimeoutError` (the old name still works). New `ArtTimeoutError` and `ArtUnavailableError`, and `exceptions.set_strict_errors()` to raise them without the legacy `AssertionError` base, as 5.0 will (#75).
- Sync thumbnail reads no longer spin forever when the TV closes the transfer socket part way, sync uploads use `sendall()`, and transfer sockets are always closed (#76).
- Docs: `docs/support-matrix.md`, `docs/power-state.md` and this changelog (#77).
- A fake TV for the tests that replays reports recorded on real TVs (#78).
- The art requests are written once in `samsungframetv/art_commands.py` and shared by the sync and async clients (#79).
- `get_thumbnail_list()` fetches each thumbnail with `get_thumbnail` on art API 2.03, which answers every `get_thumbnail_list` with error -1. Art Store items with no thumbnail are explained: they are not in the TV's thumbnail cache right now (#80).

## 4.3.0 (2026-12-09)

Art API 6.0 command completeness:

- `get_content_matte_list()` lists the default mattes of the artworks in a category.
- `get_art_picture_mode()`, `set_art_picture_mode()` and `reset_brightness()` (art API 4.3.4.0 and 6.0).
- `get_available_slideshow_intervals()` and `get_myphoto_available_memory()` (6.0 only).
- `get_photo_filter_thumbnail_list()` downloads the photo filter previews. Photo filter ids are case sensitive, eg `Ink`, `Wash`.

## 4.2.0 (2026-11-27)

2022 Frame on art API 6.0:

- `art_mode` follows the power state, as 6.0 sends no `go_to_standby` event.
- `in_artmode()` takes `ip_control`.
- `set_artmode()` returns True or False and accepts `art_mode_changed` (the 2021 sends no reply to `on`).
- `helper.split_matte_id()` and `helper.same_matte()` for upper case matte ids.
- `helper.parse_json_string()` handles `''` and HTML entities.
- diagnose redacts the transfer key and has `--watch`.

## 4.1.4 (2026-10-26)

- 2018 Frame (issue #35): `get_matte_list()` reads the art API 0.97 `matte_list` reply.
- `in_artmode()` and `on()` take a missing REST `PowerState` as on.
- diagnose shows error -9 as not supported.

## 4.1.3 (2026-10-26)

- `get_thumbnail()` and `get_thumbnail_list()` raise `ThumbnailUnavailableError` when the TV sends no thumbnail (some Art Store items).
- Art requests with no answer raise `ArtRequestTimeoutError` (still an `AssertionError`) instead of a bare assert.

## 4.1.2 (2026-10-26)

- diagnose `--upload`.
- `upload()` accepts Windows paths and matches `image_added` to its upload, so a late reply is not taken for the next upload (issues #10, #27).
- async `upload()` waits 30 s.
- diagnose tests the thumbnail of a user photo (the 2021 Frame sends none for Art Store items).

## 4.1.1 (2026-10-25)

- `get/set_slideshow_status()` and `get/set_auto_rotation_status()` work on both art API names.
- `get_brightness()` and `get_color_temperature()` pick the request from the art API version.
- `get_thumbnail()` uses `get_thumbnail_list` straight away on art API 4+.
- `get_artmode_settings()` is built from the single setting requests on art API 2.03.

## 4.1.0 (2026-10-25)

- diagnose tool and `pair()`.
- `get_thumbnail()` falls back to `get_thumbnail_list()` on 2022+ Frames.
- Art requests are sent without the key press delay and wait up to 5 s for a reply.
- Wait 1 s before connecting a secured transfer socket.

## 4.0.0 (2026-10-25)

- Renamed to `samsungframetv` (`samsungtvws` clashed with the upstream package on PyPI). `samsungframetv-compat` keeps `import samsungtvws` working.
- IP Control and `get_power_state()`.
- Async timeouts, reconnect and art service back off.
- 2017 and 2018 Frame support.
- Python 3.10+.

## 3.0.0 to 3.0.5 (2025)

Earlier versions of this fork, before the rename. See `samsungframetv/version.py` for their notes.
