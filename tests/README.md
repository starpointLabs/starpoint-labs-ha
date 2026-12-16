# Tests

Run: `.venv\Scripts\python -m pytest` (about a minute).

| File | Covers |
|---|---|
| `test_fake_preamp.py` | The fake preamp answers as a real board did (recorded replies) and as docs/interface.md says, the USB part announced on 20.81 and not on 20.71 included, and 21.07's recording (`i`, `iw`: each change raising `nr` and not `r`, silent in standby, none before 20.82) |
| `test_dsp_http.py` | The dsp-http protocol: identifying a device, reading each function, every command's exact request, a model's own keys, reserved IDs, errors, one request at a time, the retry; no Home Assistant in the protocol, the functions, the registry and the device interface |
| `test_config_flow.py` | Good host, wrong host, not a device, an unknown model taken or refused ("update the integration"), an `api` too new (flow and set-up), a preamp with and without `model`, core not started, already set up, discovery (with and without TXT records), set-up retry |
| `test_entities.py` | The DSP Preamp as 0.1.0 showed it (a fixed list: entity IDs, names, values, icons, categories, ranges, units), the unique IDs, every command, unavailable and back, refused, shut down, polling cost |
| `test_product_line.py` | Replies that lack something give no entity; an unknown model on the defaults; the test-only second model (`second_model.py`) as a data-only entry; reserved IDs refused; no entity class for one product; the device's name, model, model ID and serial number; no `/dsp/` outside the protocol module; the old domain gone |
| `test_push.py` | Waiting on a 20.08 device: changes shown at once, every ending of a wait (`wa` 0 to 4, 404, 503, 500, a bad reply, no answer, the connection ending), the poll as the fallback and back, availability, a command read once, the waiting connection closed on unload, reload and stop, older firmware polled as before, diagnostics. The fake holds a wait for under a second |
| `test_repairs.py` | The Repairs notice for a newer `api` seen while an entry runs, by the poll and by a wait: its texts and placeholders; it goes when the device is back on a known `api`, with a newer integration, and with the entry; it stays over an unload and a refused set-up |
| `test_player.py` | The source and the network player (firmware 20.17 on): older firmware keeps its 21 entities; 20.27 adds the source select and the media player (unique IDs, names, source list, features: no volume, mute, on or off); each player state, standby and shut down (off), the player stopping (unavailable); play never pauses and pause never plays, from every state and for Lyrion, UPnP and the radio, with a stale player read first, and the status read first when polled; stop, next, previous, seek, the radio's stations, the source both ways; refused commands (400, 409); the read rate (a playing track costs no `/dsp/np`, a track change one, a command one, or two when the player carries it out later); the second model with a source and no player, and with a player and no cover; diagnostics without the server's or the artwork's address |
| `test_usb_source.py` | USB as the source's third option (firmware 20.37 on): offered only where the state reports the USB part (20.71: 24 entities, three sources; 20.27: 23, two), chosen from the select and the media player, with no computer and in standby, refused when shut down and without the licence key (the firmware's reason), a USB the device reports but does not offer (unknown, one log line, offered from the next read once it is there), the USB rate line read only with the state and the part |
| `test_usb_changes.py` | Changes of the USB part arriving (20.81: `nr` raised, one a second at most): the USB rate line follows a stream stopping, a computer leaving and attaching, a stream starting and a new rate within the wait's turn-around, with one `/dsp/np` per raise and no state read; the source offering USB once the USB device starts; a run of quick changes costing at most one read per raise; a track playing meanwhile keeping its state, title and position |
| `test_usb_recording.py` | USB Recording (firmware 20.82 on; the stand-in on 21.07): the function and its key; the entity only where the state carries `src.u.i` (20.71 and 20.81 keep their 24 entities, entity IDs and unique IDs; none while the USB device has not started); Off, Recording, Silent, the reason with each of the eight texts only while Silent, one `/dsp/np` per raise and no state read; a later firmware's value unknown, nothing logged; the firmware's cases (a recording alone, another rate while the player plays, a detach, standby and the wake, an upload); a playing track undisturbed |
| `test_dropped_command.py` | A transport command the player drops (`"ok":0`, 20.34 on): the call fails with the firmware's reason as a translated message, for each reason the firmware has (no Lyrion server, for every transport command; no station on; a live stream) and for one it does not know or none; nothing read for it; `"ok":1` and 20.27's answer without `ok` succeed; the protocol's error |
| `test_plain_play_pause.py` | Plain play and pause where the state reports `pp` (20.71): play `np:6` and pause `np:7` from every state for Lyrion, UPnP and the radio, the first request each time (no read before it), never `np:1` (the radio with no station on: the call fails, "no station on"); several in a row, each doing only what it says; 20.27 keeps the guarded `np:1`; the protocol's plain commands and its refusal to put anything else in their place |
| `test_cover.py` | The cover at 300 px: Lyrion's cover and Lyrion's image proxy addresses, fetched through Home Assistant's own image proxy from a stand-in Lyrion web server (the path it was asked for); a UPnP server's artwork as it is |
| `test_diagnostics_and_texts.py` | Diagnostics redacted, every function's text present, the version in one place |

## On GitHub: two Home Assistant versions

The workflow (`.github/workflows/validate.yml`) runs the same tests twice on Linux: on Home Assistant 2026.2.3 with
Python 3.13 (`requirements_test.txt`, the lowest version the integration supports, as here), and on Home
Assistant 2026.10.4 with Python 3.14 (`requirements_test_2026_10.txt`: `pytest-homeassistant-custom-component`
0.13.375), the version the owner runs. The second runs on GitHub only: this PC has no Python 3.14.

## Home Assistant's test plugin on Windows

`pytest-homeassistant-custom-component` 0.13.316 (Home Assistant 2026.2.3, the last for Python 3.13) is
built for Linux. Three things make it run on Windows, all test-only:

- `tests/windows_shims/fcntl.py` and `resource.py`: stand-ins for two Unix modules that Home Assistant's
  `runner.py` imports for its lock file and open-file limit, which tests never use. On the path through
  `pythonpath` in `pyproject.toml`.
- `tests/conftest.py`: the plugin blocks socket creation, but asyncio's event loop on Windows needs a socket
  pair; creation is allowed again, while the plugin's other guard (connections only to 127.0.0.1) stays.
- `overrides.txt`: `lru-dict` 1.4.1 in place of the pinned 1.3.0, which has no Windows wheel for
  Python 3.13 (no C compiler here).

On Linux none of this is needed and the shims are never imported (`fcntl` and `resource` exist there).

## The fake preamp

`fake_preamp.py`, built from `recorded/20.04/`, `recorded/20.08/`, `recorded/20.27/`, `recorded/20.71/`,
`recorded/20.81/` and `recorded/21.07/` (a real board, read only) and `docs/interface.md`. It answers as 20.04 by default, as 20.08 (`firmware="20.08"`: `model`,
`product`, `api`, the device ID, and the status's tag `w`), as 20.27 (`firmware="20.27"`: also the network player,
`src.p`, `nr`, `/dsp/np`, and `src`, `np`, `seek` and the radio's station steps answered by who has the player and
the power state; `play_track()`, `set_player()`, `player_started`, `player_delay`), or as 20.71
(`firmware="20.71"`: also USB, `src:3` and `src:2`'s three steps, the USB part `src.u` changed by `set_usb()`
without moving `r` or `nr`, `src.p.pp` with plain play `np:6` and pause `np:7`, and a transport command that cannot
be carried out now dropped, the answer saying so with `ok` and `why`), or as 20.81 (`firmware="20.81"`: also
`src.usbfs`, and a change of the USB part, by `set_usb()`, the source or the power, raising `nr` as 20.76 on does:
one raise a second at most, `usb_gap_s`, the latest state always announced, a change undone inside the second
raising nothing; `usb_raises` counts them), or as 21.07 (`firmware="21.07"`: also a computer recording over USB,
20.82 on: `src.u.i` and, while it is 2, `src.u.iw`, set by `set_usb(i=..., iw=...)`, a recording in standby silent
with "standby" as the firmware words it, each change announced as the rest of the USB part). It keeps state
(two presets, groups, modes, power), and can be slow (`delay`), answer 503 (`CORE_NOT_STARTED`), send HTML
(`BAD_REPLY`), drop (`DROP`, `drop_next`) or hang (`HANG`) a request, carry out standby and shutdown a moment
later (`power_delay`), go away and come back (`go_away()`, `come_back()`), and report `model` and `api` as
firmware 20.06 on does, on top of an older reply (`report_model=True`), report a product name (`product=`), and change each state or status
reply before it goes (`edit_state`, `edit_status`: a reply without the mode list, with two groups, without the
input keys).

With 20.08 it also answers `/dsp/wait/<tag>` as the preamp does (docs/interface.md, section 9), held for
`hold_s` seconds: every ending can be made (`others_held` for `wa` 3, `restart()` for `wa` 4 with no close from
its side, `wait_missing` for 404, `wait_error` for 503 and 500, `wait_bad_reply`, `wait_hangs`, `go_away()`),
and it counts whether the client closed its waiting connection (`waits_closed_by_client`, `closed_after_end`).
