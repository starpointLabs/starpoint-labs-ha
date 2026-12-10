"""The protocols Starpoint Labs devices speak, one module each. No Home Assistant in them.

``PROTOCOLS`` gives, per protocol: how to ask a device at an address what it is (before its model is known),
the newest interface version (``api``) the integration knows for it, and the protocol with its default keys,
for a model the registry does not have. A new protocol is a new module here and one entry in this table.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import aiohttp

from ..device import DeviceIdentity, DeviceProtocol
from . import dsp_http


@dataclass(frozen=True)
class ProtocolInfo:
    identify: Callable[[str, int, aiohttp.ClientSession], Awaitable[DeviceIdentity]]
    api: int
    generic: DeviceProtocol


PROTOCOLS: dict[str, ProtocolInfo] = {
    dsp_http.NAME: ProtocolInfo(identify=dsp_http.identify, api=dsp_http.API, generic=dsp_http.DspHttp()),
}
