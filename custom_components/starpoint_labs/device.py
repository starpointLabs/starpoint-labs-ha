"""What the integration needs from any Starpoint Labs device, whatever protocol it speaks. No Home Assistant in it.

The coordinator, the config flow and the entities reach a device through these names only. A protocol module
(``protocols/``) implements them; it reads and writes the functions of ``functions.py`` in its own terms.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Protocol, runtime_checkable

import aiohttp


class DeviceError(Exception):
    """Anything that went wrong talking to the device."""


class DeviceOfflineError(DeviceError):
    """No answer: no connection, the connection dropped, or the request timed out (restarting, powered off)."""


class DeviceBusyError(DeviceError):
    """The device answered but cannot serve the request now (it has not finished starting, or asks to wait)."""


class DeviceRefusedError(DeviceError):
    """The device refused the command."""

    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason  # the device's own word for why

    @property
    def shut_down(self) -> bool:
        """Refused because the device is shut down (it takes only the command that powers it on)."""
        return self.reason == "shutdown"


# Why a device did not carry out an action it took (DeviceDroppedError.why): the same for every protocol
DROPPED_NO_SERVER = "no_server"  # the player's music server (Lyrion) is not connected
DROPPED_NO_STATION = "no_station"  # the radio has the player, and no station is on
DROPPED_LIVE_STREAM = "live_stream"  # a live stream has no position to seek to


class DeviceDroppedError(DeviceError):
    """The device answered the request but did not carry out the action, which cannot be done now; nothing is kept
    to be done later. ``why``: one of the DROPPED_* reasons, or None for one this integration does not know;
    ``reason``: the device's own words (may be empty)."""

    def __init__(self, reason: str, why: str | None, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.why = why


class DeviceBadReplyError(DeviceError):
    """Something answered, but not as the device should (not its format, parts missing, not a known device)."""


class DeviceNoPushError(DeviceError):
    """The device does not offer waiting for a change at this moment (404): it is polled, and asked again later."""


class AnotherDeviceError(DeviceError):
    """The unit that answers at the entry's address reports another device ID than the entry's: it is not the
    entry's device (two units with one name, or a unit replaced). Nothing it says is taken in, nothing is sent."""

    def __init__(self, expected: str, found: str) -> None:
        super().__init__(f"another device answers: ID ...{found[-4:]}, not ...{expected[-4:]}")
        self.expected = expected  # the entry's device ID
        self.found = found  # the ID the unit reports


class DeviceUnsupportedError(DeviceError):
    """The device needs a newer version of the integration: its interface version is newer than this one knows,
    or it names a model or protocol this version cannot serve."""

    def __init__(self, model: str, message: str, api: int | None = None, known: int | None = None) -> None:
        super().__init__(message)
        self.model = model
        self.api = api  # the device's interface version, when that is why (else None)
        self.known = known  # the newest this version of the integration knows


@dataclass(frozen=True)
class DeviceIdentity:
    """What a device says it is, read once when it is added."""

    model: str  # the model's machine name, as reported ("dsp-preamp"), or as recognised (reported False)
    product: str | None  # the product's own name ("DSP Preamp"), when the device reports one
    reported: bool  # the device said so itself; False: recognised by what it answers (firmware before 20.06)
    api: int | None  # the version of the device's interface, when it reports one
    device_id: str  # empty when the device has none
    firmware: str


@dataclass(frozen=True)
class Command:
    """One change to send: a function (``functions.py``) and its new value, or one of its actions.

    The value is a number for a number, a bool for a switch, and the option's index (0 for the first) for a
    select. ``index`` is the item (1 for the first) of a numbered function, None otherwise. ``action`` is one of a
    function's actions (``functions.PLAYER_ACTIONS`` for a player), with its value where it takes one (seek: the
    position, s); None for a plain change. ``plain``: a play or pause sent as the device's command that does only
    that (``PlayerInfo.plain_play_pause``), never its toggle.
    """

    function: str
    value: float | int | bool = 0
    index: int | None = None
    action: str | None = None
    plain: bool = False


# A player's states, as a protocol reports them. SEARCHING: the player has started but has nothing to play from
# (no server yet); IDLE: on, with nothing playing (a stopped track's text may stay).
PLAYING, PAUSED, BUFFERING, IDLE, SEARCHING = "playing", "paused", "buffering", "idle", "searching"
PLAYER_STATES = (PLAYING, PAUSED, BUFFERING, IDLE, SEARCHING)
# Who has a player: a Lyrion (Logitech Media Server) server, a UPnP control app, the device's own internet radio.
LYRION, UPNP, RADIO = "lyrion", "upnp", "radio"


@dataclass(frozen=True)
class PlayerInfo:
    """A media player's part of a reply, in the device's terms translated by its protocol."""

    state: str | None  # one of PLAYER_STATES; None: a state this version does not know
    controller: str | None = None  # LYRION, UPNP, RADIO; None: nobody yet
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    duration: float | None = None  # s; None: unknown (a live stream)
    position: float | None = None  # s, as the device counted it when the reply was made
    cover: str | None = None  # an address on the owner's network that Home Assistant fetches itself; None: none
    seekable: bool = False  # a seek is carried out (a track of known length, not a live stream)
    play_from_idle: bool = False  # play in IDLE starts something (a server's playlist, an app's track)
    # The device says it has a play that never pauses and a pause that never plays: they are sent as they are, with
    # no read first. False: play and pause may be one toggle, sent only where the state makes them right.
    plain_play_pause: bool = False


@dataclass(frozen=True)
class StateInfo:
    """A reading with fixed states (a sensor whose function lists them): which, and the device's own words for why,
    where it gives some. Both as the protocol found them; the function says what each state means."""

    state: int | None  # the index of the function's state; None: a value this version does not know
    reason: str | None = None  # the device's text beside it (not translated: it is the device's); None: none


@dataclass(frozen=True)
class DeviceReading:
    """One reply, the cheap status or the full state, in functions."""

    revision: int  # changes whenever the state does: only equality means anything
    values: Mapping[str, Any]  # function -> its value as the device sent it; a list for a numbered function
    options: Mapping[str, int] = field(default_factory=dict)  # a select whose options the device lists: how many
    # A select with fixed options of which the device offers some only when it reports what they need (a source
    # the firmware has): the options it offers in this reply, by index from 0. A select not in it offers them all.
    offered: Mapping[str, frozenset[int]] = field(default_factory=dict)
    firmware: str = ""  # the state's only
    device_id: str = ""  # empty while the device has none
    model: str | None = None  # as reported, from DSP Preamp firmware 20.06
    product: str | None = None  # the product's own name, as reported, from DSP Preamp firmware 20.06
    api: int | None = None
    # Push: the device's tag for this moment (opaque, compared whole), and in the state the longest time in
    # seconds the device holds a wait. None: the device offers no waiting.
    token: str | None = None
    hold: float | None = None
    # The device's fast-changing part (a player): its revision, in the status, the state and the part's own reply
    # (None: the device has no such part). A reply of the part alone (``read_part``) speaks for the functions in
    # ``part``: one of them it does not carry is gone.
    part_revision: int | None = None
    part: frozenset[str] = frozenset()
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)  # for diagnostics


class WaitEnd(IntEnum):
    """How a wait for a change ended."""

    NOW = 0  # at once: the token was not the device's present one
    CHANGED = 1  # something changed while it waited
    TIMED_OUT = 2  # the device's own time limit passed with no change (the same token)
    NO_ROOM = 3  # not held: the device holds as many waits as it can, for other clients
    RESTARTING = 4  # the device is about to restart; the connection is closed


@dataclass(frozen=True)
class DeviceChange:
    """The answer to a wait: the device's status at that moment (with its new token), and how it came."""

    status: DeviceReading
    end: WaitEnd


class Device(Protocol):
    """One device, reached through its protocol. Requests are sent one at a time."""

    host: str
    private_keys: frozenset[str]  # keys of the raw replies that diagnostics hide
    counted_keys: frozenset[str]  # dotted paths of lists in the raw state that diagnostics give as their length

    @property
    def base_url(self) -> str:
        """The device's own page, for Home Assistant's device page."""

    async def read_status(self) -> DeviceReading: ...

    async def read_state(self) -> DeviceReading:
        """Raises DeviceUnsupportedError when the device's interface version is newer than the protocol knows."""

    async def send(self, *commands: Command) -> int:
        """Send the commands in one request. Returns the revision the device answers with."""


@runtime_checkable
class WaitingDevice(Device, Protocol):
    """A device that can tell when it changes. Optional: a device without it is polled."""

    async def wait_for_change(self, token: str, limit: float) -> DeviceChange:
        """Ask the device to answer when its status is no longer the one ``token`` names, or when its own time
        limit passes. On a connection of its own, beside the other requests, and closed when the wait ends,
        whatever the ending (cancelled too). Raises DeviceNoPushError when the device has no waiting, and the
        other DeviceErrors as the other requests do; DeviceOfflineError when the connection ends or ``limit``
        seconds pass with no answer."""


@runtime_checkable
class PartDevice(Device, Protocol):
    """A device with a part that changes without its revision (a player): read alone, and only when the part's
    revision in a status moved. Optional."""

    part_functions: frozenset[str]  # the functions the part's reply carries
    private_paths: frozenset[str]  # dotted paths of the raw replies that diagnostics hide (an address)

    async def read_part(self) -> DeviceReading:
        """The part alone, with its revision (``part_revision``) and the functions it speaks for (``part``)."""


class DeviceProtocol(Protocol):
    """How to reach one model: a protocol, set up with that model's keys and commands."""

    name: str  # "dsp-http"

    def connect(self, host: str, port: int, session: aiohttp.ClientSession) -> Device: ...

    def is_device_id(self, text: str) -> bool:
        """Whether a text has the form of a device ID on this protocol: an entry's unique ID is one once the
        firmware reported it, and a host name or address before."""
