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
    """One change to send: a function (``functions.py``) and its new value.

    The value is a number for a number, a bool for a switch, and the option's index (0 for the first) for a
    select. ``index`` is the item (1 for the first) of a numbered function, None otherwise.
    """

    function: str
    value: float | int | bool
    index: int | None = None


@dataclass(frozen=True)
class DeviceReading:
    """One reply, the cheap status or the full state, in functions."""

    revision: int  # changes whenever the state does: only equality means anything
    values: Mapping[str, Any]  # function -> its value as the device sent it; a list for a numbered function
    options: Mapping[str, int] = field(default_factory=dict)  # a select whose options the device lists: how many
    firmware: str = ""  # the state's only
    device_id: str = ""  # empty while the device has none
    model: str | None = None  # as reported, from DSP Preamp firmware 20.06
    product: str | None = None  # the product's own name, as reported, from DSP Preamp firmware 20.06
    api: int | None = None
    # Push: the device's tag for this moment (opaque, compared whole), and in the state the longest time in
    # seconds the device holds a wait. None: the device offers no waiting.
    token: str | None = None
    hold: float | None = None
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


class DeviceProtocol(Protocol):
    """How to reach one model: a protocol, set up with that model's keys and commands."""

    name: str  # "dsp-http"

    def connect(self, host: str, port: int, session: aiohttp.ClientSession) -> Device: ...

    def is_device_id(self, text: str) -> bool:
        """Whether a text has the form of a device ID on this protocol: an entry's unique ID is one once the
        firmware reported it, and a host name or address before."""
