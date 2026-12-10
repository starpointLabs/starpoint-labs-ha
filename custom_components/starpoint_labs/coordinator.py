"""One update coordinator per device: the cheap status every few seconds, the full state only when it changed."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, SCAN_INTERVAL, SETTLE_DELAY, SETTLE_TRIES
from .device import (
    Command,
    Device,
    DeviceBadReplyError,
    DeviceBusyError,
    DeviceError,
    DeviceOfflineError,
    DeviceReading,
    DeviceRefusedError,
    DeviceUnsupportedError,
)
from .functions import FUNCTIONS, convert

if TYPE_CHECKING:
    from .models import Model

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeviceData:
    """The last full state and the last status, and every function's value from them."""

    state: DeviceReading
    status: DeviceReading
    values: Mapping[str, Any]  # function -> its value (a tuple for a numbered function)
    options: Mapping[str, int]  # a select whose options the device lists: how many

    @classmethod
    def of(cls, state: DeviceReading, status: DeviceReading) -> DeviceData:
        """Raises DeviceBadReplyError when a value is not what its function holds."""
        values: dict[str, Any] = {}
        for reading in (state, status):
            for fid, raw in reading.values.items():
                try:
                    values[fid] = convert(FUNCTIONS[fid], raw)
                except (TypeError, ValueError) as err:
                    raise DeviceBadReplyError(f"{fid}: {err}") from err
        return cls(state=state, status=status, values=values, options={**state.options, **status.options})

    @property
    def product(self) -> str | None:
        return self.state.product


class StarpointCoordinator(DataUpdateCoordinator[DeviceData]):
    """Keeps one device's data."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, device: Device, model: Model) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {device.host}",
            update_interval=SCAN_INTERVAL,
            always_update=False,
        )
        self.device = device
        self.model = model
        self.state_reads = 0  # how many times the full state was read (diagnostics)

    @property
    def shown_name(self) -> str:
        """The device's name: the product it reports, else the model's display name."""
        return (self.data.product if self.data else None) or self.model.display_name

    @property
    def _names(self) -> dict[str, str]:
        return {"name": self.shown_name}

    async def _read(self, prev: DeviceData | None, force_state: bool = False) -> DeviceData:
        status = await self.device.read_status()
        if force_state or prev is None or status.revision != prev.state.revision:
            state = await self.device.read_state()
            self.state_reads += 1
        else:
            state = prev.state
        return DeviceData.of(state, status)

    async def _async_update_data(self) -> DeviceData:
        try:
            return await self._read(self.data)
        except DeviceUnsupportedError as err:
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key="unsupported", translation_placeholders={"model": err.model}
            ) from err
        except DeviceOfflineError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="offline", translation_placeholders=self._names
            ) from err
        except DeviceBusyError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="busy", translation_placeholders=self._names
            ) from err
        except DeviceError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="bad_reply",
                translation_placeholders={**self._names, "error": str(err)},
            ) from err

    async def async_command(self, command: Command, settled: Callable[[DeviceData], bool] | None = None) -> None:
        """Send a command, then read the state again so entities show what the device has, not what was asked.

        ``settled`` is for commands the device's main loop carries out a moment later (standby, shutdown): the
        state is read again, a few times, until it holds.
        """
        try:
            await self.device.send(command)
        except DeviceRefusedError as err:
            if err.shut_down:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="shut_down", translation_placeholders=self._names
                ) from err
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="refused",
                translation_placeholders={**self._names, "reason": err.reason},
            ) from err
        except DeviceOfflineError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="offline", translation_placeholders=self._names
            ) from err
        except DeviceBusyError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="busy", translation_placeholders=self._names
            ) from err
        except DeviceBadReplyError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="bad_reply",
                translation_placeholders={**self._names, "error": str(err)},
            ) from err
        try:
            data = await self._read(self.data, force_state=True)
            for _ in range(SETTLE_TRIES if settled is not None else 0):
                if settled is not None and settled(data):
                    break
                await asyncio.sleep(SETTLE_DELAY)
                data = await self._read(data)
        except DeviceError:
            # The command went through; the regular poll shows the result (or the device going away).
            await self.async_request_refresh()
            return
        self.async_set_updated_data(data)


@dataclass(frozen=True)
class RuntimeData:
    """What a set-up entry holds: its coordinator, its model and its entities, by platform."""

    coordinator: StarpointCoordinator
    model: Model
    entities: Mapping[Platform, Sequence[Entity]]


type StarpointConfigEntry = ConfigEntry[RuntimeData]
