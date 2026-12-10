# How the power state is worked out

`get_power_state()` returns one of:

| State     | Meaning                                                    |
| --------- | ---------------------------------------------------------- |
| `off`     | the TV can't be reached at all (unplugged, or deep sleep)  |
| `standby` | the TV is reachable but the screen is off                  |
| `tv`      | the screen is on, watching TV or an input                  |
| `art`     | the screen is on, in art mode                              |
| `on`      | the screen is on, but art mode could not be worked out     |

No single source the TV offers gets this right on every model and firmware, so the library combines up to three. This page explains how, so you can tell why a state came out the way it did. Run your code with `logging.DEBUG` to see each step.

## The three sources

**IP Control** (JSON-RPC on port 1516, or 1515 before 2020, see the README). It is the most reliable source when it answers. `powerControl` says `powerOn` or `powerOff`, and `artModeControl` says whether art mode is on. It has to be enabled and paired on the TV, so it is optional.

- `powerControl` is asked first, because in standby the 2022 Frame still answers `artModeOn` (the flag is stale).
- A refused connection usually means standby. The 2021 Frame refuses IP Control in standby, while the 2022 answers `powerOff`.
- An unreachable host means `off`.
- But a refused connection is only a guess. The 2021 also refuses IP Control for up to a minute after waking. If it woke straight into art mode, it keeps refusing until its next wake into TV mode. `SamsungTVIPControl.read_power_state()` returns the state and whether it was only that guess.

**REST** (`http://<tv>:8001/api/v2/`, always available). `device.PowerState` is `on` or `standby`. It can't tell art mode from TV mode. 2025 Frames report `standby` while in art mode (issue #33), and TVs older than 2018 don't report `PowerState` at all, which is taken as on.

**The art channel** (the art websocket). `get_artmode()` says `on` or `off`. But art API 6.0 (the 2022 Frame since its November 2026 firmware) still says `on` in standby, so on its own the art channel can't tell art mode from standby.

## How they are combined

1. If IP Control is given and answers `powerOn` (art or TV), that is the answer.
2. Otherwise REST is asked. If IP Control said standby from a refused connection, but REST says `on`, the IP Control guess is dropped. This is the 2021 just after waking.
3. If IP Control still says standby, the answer is `standby`.
4. If REST says `on` (or `standby`), the art channel is asked for art mode, waiting at most 5 seconds.
5. Then:
   - REST did not answer: `off`, or IP Control's state if it had one.
   - REST `on`: `art` or `tv` from the art channel, or `on` if the art channel did not answer.
   - REST `standby`, art channel `on`, model year 2025 or later: `art` (issue #33).
   - Otherwise: `standby`.

The result also updates `art.art_mode`, so it doesn't stay on after the TV goes to standby (art API 6.0 sends no `go_to_standby` event to clear it).

The logic is in `ipcontrol.derive_power_state()` and `ipcontrol.check_refused_standby()`, which are plain functions you can call with your own readings.

## Events, and why polling is still needed

The art channel also sends events:

| Event                          | Sent by                 | Meaning                     |
| ------------------------------ | ----------------------- | --------------------------- |
| `art_mode_changed`             | all                     | art mode switched on or off |
| `go_to_standby`                | art API 2.03 to 4.3.4.0 | the TV is going to standby  |
| `wakeup`                       | art API 2.03 to 4.3.4.0 | the TV woke up              |

The art app on 6.0 no longer sends `go_to_standby` or `wakeup` (the code that built them is gone from the decompiled app). 6.0 also sends `art_mode_changed` off on its way to standby, so that event alone doesn't mean TV mode. `get_capabilities().sends_power_events` says which kind of TV you have.

The art websocket can also drop while the TV is in standby (the 2021 drops it within about 20 seconds), so events sent while it is down are lost. With `auto_reconnect = True` the async clients reconnect with back off, and the art client asks for the art mode again once reconnected.

## watch_power_state()

`SamsungTVAsyncArt.watch_power_state(callback, ip_control=None, confirm=2, trust_events=True)` puts all of this together:

- It calls `get_power_state()` every 2 seconds for a minute after a change, then every 30 seconds.
- Any of the events above triggers a check straight away.
- A new state is only reported once `confirm` checks in a row agree. This skips the in-between states while a TV wakes or goes to standby.
- With `trust_events`, a state that agrees with the event that triggered the check is reported at once: `go_to_standby` and standby, `art_mode_changed` on and art, and `wakeup` with an on state when IP Control is given. `art_mode_changed` off still waits for `confirm`, because 6.0 also sends it on the way to standby.
- A check that takes more than 10 seconds is skipped rather than read as `off`.

Typical delays seen on a 2021 and a 2022 Frame:

| Situation                                          | Delay      |
| -------------------------------------------------- | ---------- |
| IP Control answering                               | 0.4 to 1.4 s |
| IP Control refusing, art channel only              | 3 to 5 s (under 1 s when an event agrees, #74) |
| Wake while the art websocket was down (2021)       | about 4 s after the TV is reachable |
| 6.0 (no events), between polls                     | up to 2 s, or 30 s once things have been quiet for a minute |

## Things the TV does that look like bugs

- A Frame wakes in the mode it was in when it went to standby. Turned off from TV mode, it comes back in TV mode, and `tv` is the right answer. If you want art, check after the wake and switch.
- The 2022 Frame on 6.0 ignores `set_artmode_status` while it is booting, so `set_artmode()` can return False just after a wake. Try again a few seconds later.
- The TV sometimes resends an error reply 60 seconds after the request it answered. The library ignores replies that match no pending request.
