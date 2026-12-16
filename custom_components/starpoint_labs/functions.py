"""The functions: every control and reading the product line has, each defined once, with no product in it.

A function's defaults (its shown name, range, step, unit, category; its icon is the icons.json entry of its
name) are what the DSP Preamp uses. A model's registry entry (``models.py``) may change, per function, only the
fields in ``CUSTOMISABLE``: data, no code. How a function is read and sent is the protocol's (``protocols/``).

A device gets a function when its reply carries what the function reads; a numbered function once per item
the reply lists. No Home Assistant in this module.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from .device import PlayerInfo, StateInfo

NUMBER, SWITCH, SELECT, SENSOR, BINARY_SENSOR = "number", "switch", "select", "sensor", "binary_sensor"
MEDIA_PLAYER = "media_player"

# What a player does (``device.Command.action``). No volume, no mute, no on and off: those are functions of their own.
PLAYER_ACTIONS = ("play", "pause", "stop", "next", "previous", "seek")


@dataclass(frozen=True)
class Function:
    id: str  # the function's ID: part of the entities' unique IDs, never changed
    platform: str  # NUMBER, SWITCH, SELECT, SENSOR, BINARY_SENSOR or MEDIA_PLAYER
    name: str  # the shown name: a key of strings.json's entity.<platform> (and of icons.json for the icon)
    numbered: bool = False  # one entity per item the device lists ("Group {n} Trim"); unique ID ends in _<n>
    min: float | None = None  # a number's range and step
    max: float | None = None
    step: float | None = None
    unit: str | None = None
    slider: bool = False
    # A select's fixed options; its value is the index. None given: no entity. The device may offer only some of
    # them, by what its reply reports (the protocol's ``offered``): the others are left out while it does not.
    # A sensor's fixed states: the keys of its texts (strings.json, ``state``); its value is a StateInfo.
    options: tuple[str, ...] = ()
    listed_option: str | None = None  # a select whose options the device lists: how each is shown ({n} from 1)
    category: str | None = None  # "diagnostic" or "config"; None for a primary entity
    empty: str | None = None  # a sensor's text when the device has no value for it
    settles: bool = False  # the device carries it out a moment later: read again until it shows
    # A sensor with fixed states: the attribute that carries the device's own words for why, where it gives some
    reason: str | None = None


FUNCTIONS: dict[str, Function] = {
    f.id: f
    for f in (
        Function("volume", NUMBER, "volume", min=-80.0, max=24.0, step=0.5, unit="dB", slider=True),
        Function("mute", SWITCH, "mute"),
        Function("standby", SWITCH, "standby", settles=True),  # shown on: standby and not shut down
        Function("shutdown", SWITCH, "shutdown", settles=True),  # off is the one command a shut-down device takes
        Function("preset", SELECT, "preset", options=("A", "B")),
        Function(
            "group_trim", NUMBER, "group_trim", numbered=True, min=-20.0, max=6.0, step=0.5, unit="dB", slider=True
        ),
        Function("group_mute", SWITCH, "group_mute", numbered=True),
        Function("group_name", SENSOR, "group_name", numbered=True, category="diagnostic"),
        # Recalls a mode; a mode never stored takes the setup as it is.
        Function("mode", SELECT, "mode", listed_option="Mode {n}"),
        Function("mode_name", SENSOR, "mode_name", empty="None"),  # the active mode's name
        Function("input_signal", BINARY_SENSOR, "input_signal"),  # the input is locked to a signal
        Function("input_format", SENSOR, "input_format"),  # the input's rate and format, as the device words it
        Function("usb_format", SENSOR, "usb_format"),  # the USB input's rate and format, as the device words it
        # What a computer records from the device over USB: nothing, the device's output, or silence (and why)
        Function("usb_recording", SENSOR, "usb_recording", options=("off", "recording", "silent"), reason="reason"),
        # The input or source that plays (set down as `source` on 2026-12-09). Its options are the model's list.
        Function("source", SELECT, "source"),
        # The device's media player: what plays and its transport (PLAYER_ACTIONS); shows its source as well.
        Function("player", MEDIA_PLAYER, "player"),
    )
}

# What a model's entry may change, per function.
CUSTOMISABLE = frozenset({"name", "min", "max", "step", "unit", "category", "options"})

# Set down for later products (owner, 2026-12-09): names and meanings in docs/interface.md, section 8. No entity,
# text, key or command for any of them until a firmware reports one. Nothing else may use these IDs. ("source" was
# here; it is a function now, with that meaning.)
RESERVED = frozenset(
    {
        "output_level",
        "output_mute",
        "volume_limit",
        "startup_volume",
        "bass",
        "treble",
        "balance",
        "subwoofer_level",
        "sound_mode",
        "limiter",
        "compressor",
        "clipping",
        "temperature",
        "fault",
        "firmware_version",
        "wifi_signal",
        "auto_standby",
        "auto_standby_delay",
        "display_brightness",
        "display_accent",
        "status_light",
        "panel_lock",
        "remote_control",
        "identify",
        "restart",
        "channel_role",
        "trigger_output",
        "media_player",
        "firmware_update",
    }
)


def check_function_ids(ids: Any, who: str) -> None:
    """Every ID is a defined function; a reserved one is refused."""
    for fid in ids:
        if fid in RESERVED:
            raise ValueError(f"{who}: {fid!r} is reserved for a later function")
        if fid not in FUNCTIONS:
            raise ValueError(f"{who}: no function {fid!r}")


def customise(changes: Mapping[str, Mapping[str, Any]], who: str) -> dict[str, Function]:
    """The functions as a model shows them: the defaults with the model's changes. Checks the changes."""
    check_function_ids(changes, who)
    out = dict(FUNCTIONS)
    for fid, change in changes.items():
        bad = set(change) - CUSTOMISABLE
        if bad:
            raise ValueError(f"{who}: {fid}: {sorted(bad)} cannot be changed per model")
        out[fid] = replace(FUNCTIONS[fid], **change)
    return out


def _one(f: Function, v: Any) -> Any:
    if f.platform == MEDIA_PLAYER:
        if not isinstance(v, PlayerInfo):
            raise TypeError(f"{f.id}: not a player's part")
        return v
    if f.platform == NUMBER:
        x = float(v)
        if not math.isfinite(x):
            raise ValueError(f"{f.id}: not a number")
        return x
    if f.platform in (SWITCH, BINARY_SENSOR):
        if not isinstance(v, (bool, int)):
            raise TypeError(f"{f.id}: not 0 or 1")
        return bool(v)
    if f.platform == SELECT:
        return None if v is None else int(v)
    if f.platform == SENSOR and f.options:
        if not isinstance(v, StateInfo):
            raise TypeError(f"{f.id}: not a state")
        return v
    return None if v is None else str(v)


def convert(f: Function, v: Any) -> Any:
    """A value as the device sent it, as the function holds it. Raises TypeError or ValueError."""
    if f.numbered:
        if not isinstance(v, list):
            raise TypeError(f"{f.id}: not a list")
        return tuple(_one(f, x) for x in v)
    return _one(f, v)
