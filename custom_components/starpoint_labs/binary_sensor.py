"""Binary sensors: those the device's model builds (models.py)."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import StarpointConfigEntry
from .entity import add_model_entities

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: StarpointConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    add_model_entities(entry, Platform.BINARY_SENSOR, async_add_entities)
