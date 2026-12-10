"""What the integration needs from any Starpoint Labs device, whatever protocol it speaks. No Home Assistant in it.

The coordinator, the config flow and the entities reach a device through these names only. A protocol module
(``protocols/``) implements them; it reads and writes the functions of ``functions.py`` in its own terms.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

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


class DeviceUnsupportedError(DeviceError):
    """The device needs a newer version of the integration: its interface version is newer than this one knows,
    or it names a model or protocol this version cannot serve."""

    def __init__(self, model: str, message: str) -> None:
        super().__init__(message)
        self.model = model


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
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)  # for diagnostics


class Device(Protocol):
    """One device, reached through its protocol. Requests are sent one at a time."""

    host: str
    private_keys: frozenset[str]  # keys of the raw replies that diagnostics hide

    @property
    def base_url(self) -> str:
        """The device's own page, for Home Assistant's device page."""

    async def read_status(self) -> DeviceReading: ...

    async def read_state(self) -> DeviceReading:
        """Raises DeviceUnsupportedError when the device's interface version is newer than the protocol knows."""

    async def send(self, *commands: Command) -> int:
        """Send the commands in one request. Returns the revision the device answers with."""


class DeviceProtocol(Protocol):
    """How to reach one model: a protocol, set up with that model's keys and commands."""

    name: str  # "dsp-http"

    def connect(self, host: str, port: int, session: aiohttp.ClientSession) -> Device: ...
