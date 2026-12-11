"""Starpoint Labs: the company's products in Home Assistant, one device per entry. Today the DSP Preamp."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_MODEL, CONF_PROTOCOL, DEFAULT_PORT, DOMAIN
from .coordinator import (
    RuntimeData,
    StarpointConfigEntry,
    StarpointCoordinator,
    another_device_issue_id,
    newer_api_issue_id,
)
from .entity import build_entities
from .models import resolve

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: StarpointConfigEntry) -> bool:
    """Connect to one device and set up the entities of the functions it reports."""
    model = resolve(entry.data.get(CONF_MODEL), entry.data.get(CONF_PROTOCOL))
    if model is None:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unsupported",
            translation_placeholders={"model": str(entry.data.get(CONF_MODEL))},
        )
    device = model.protocol.connect(
        entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT), async_get_clientsession(hass)
    )
    coordinator = StarpointCoordinator(hass, entry, device, model)
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_api_known()  # a notice from before (a newer interface) is settled: this version knows it
    coordinator.async_device_known()  # and one of another unit answering: the entry's own answered
    entry.runtime_data = RuntimeData(coordinator, model, build_entities(coordinator))

    _adopt_device_id(hass, entry, coordinator)
    entry.async_on_unload(coordinator.async_add_listener(_device_follower(hass, entry, coordinator)))

    await hass.config_entries.async_forward_entry_setups(entry, list(entry.runtime_data.entities))
    coordinator.async_start_push()  # waits on the device when it offers it; else the poll goes on
    return True


async def async_unload_entry(hass: HomeAssistant, entry: StarpointConfigEntry) -> bool:
    # First the waiting connection: a wait left open keeps one of the device's places for waits until it times out
    await entry.runtime_data.coordinator.async_stop_push()
    return await hass.config_entries.async_unload_platforms(entry, list(entry.runtime_data.entities))


async def async_remove_entry(hass: HomeAssistant, entry: StarpointConfigEntry) -> None:
    """The entry removed: its Repairs notices go with it."""
    ir.async_delete_issue(hass, DOMAIN, newer_api_issue_id(entry.entry_id))
    ir.async_delete_issue(hass, DOMAIN, another_device_issue_id(entry.entry_id))


def _adopt_device_id(hass: HomeAssistant, entry: StarpointConfigEntry, coordinator: StarpointCoordinator) -> None:
    """Once the firmware reports a device ID (empty on DSP Preamp firmware 20.05 and older), it becomes the
    entry's unique ID.

    Entities and the device are keyed by the entry, so nothing else changes. The DSP Preamp's device ID is its
    Ethernet MAC from firmware 20.06 (seen on 20.08); until then the unique ID is the host as entered.
    """
    device_id = coordinator.data.state.device_id.lower()
    if not device_id or entry.unique_id == device_id or coordinator.stored_device_id is not None:
        return  # an entry with a device ID keeps it: another ID is another unit (coordinator._check_device)
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id != entry.entry_id and other.unique_id == device_id:
            _LOGGER.warning(
                "%s reports device ID %s, which another entry (%s) already has",
                entry.data[CONF_HOST],
                device_id,
                other.title,
            )
            return
    hass.config_entries.async_update_entry(entry, unique_id=device_id)


def _device_follower(hass: HomeAssistant, entry: StarpointConfigEntry, coordinator: StarpointCoordinator):
    """Keep the device's firmware version and serial number current after a firmware update from its page.

    Its name is left alone: a name the user gave it is never overwritten, and a new product name shows at the
    next set-up of the entry.
    """
    seen = {"fr": coordinator.data.state.firmware, "id": coordinator.data.state.device_id}

    @callback
    def _follow() -> None:
        data = coordinator.data
        if data is None or (data.state.firmware, data.state.device_id) == (seen["fr"], seen["id"]):
            return
        seen["fr"], seen["id"] = data.state.firmware, data.state.device_id
        registry = dr.async_get(hass)
        device = next(
            (
                d
                for d in dr.async_entries_for_config_entry(registry, entry.entry_id)
                if (DOMAIN, entry.entry_id) in d.identifiers
            ),
            None,
        )
        if device is not None:
            registry.async_update_device(
                device.id, sw_version=data.state.firmware, serial_number=data.state.device_id or None
            )

    return _follow
