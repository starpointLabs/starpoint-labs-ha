"""The entities: one class per entity type, for any function of any model. No class belongs to one product.

At each set-up of an entry the device's first status and state decide which functions it gets: those whose
values its replies carry; a numbered function once per item listed, a select with listed options only when the
list has items. Nothing appears or disappears until the entry is set up again.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory, Platform
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import DeviceData, StarpointConfigEntry, StarpointCoordinator
from .device import Command
from .functions import BINARY_SENSOR, NUMBER, SELECT, SENSOR, SWITCH, Function


def device_info(coordinator: StarpointCoordinator) -> DeviceInfo:
    """The device as Home Assistant shows it: the product's own name when it reports one, else the registry's
    display name, else the model as reported; the reported model as model ID; the device ID as serial number."""
    data = coordinator.data
    shown = coordinator.shown_name
    info = DeviceInfo(
        identifiers={(DOMAIN, coordinator.config_entry.entry_id)},
        name=shown,
        manufacturer=MANUFACTURER,
        model=shown,
        model_id=data.state.model or coordinator.model.name,
        sw_version=data.state.firmware,
        configuration_url=f"{coordinator.device.base_url}/",
    )
    if data.state.device_id:
        info["serial_number"] = data.state.device_id
    return info


class FunctionEntity(CoordinatorEntity[StarpointCoordinator]):
    """One function of the entry's one device; for a numbered function, one item (``n`` from 1).

    Unique ID: ``<entry id>_<function>``, or ``<entry id>_<function>_<n>``. Never changes.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: StarpointCoordinator, function: Function, n: int | None = None) -> None:
        super().__init__(coordinator)
        self.function = function
        self.n = n
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{function.id}" if n is None else f"{entry_id}_{function.id}_{n}"
        self._attr_translation_key = function.name
        if n is not None:
            self._attr_translation_placeholders = {"n": str(n)}
        if function.category is not None:
            self._attr_entity_category = EntityCategory(function.category)
        self._attr_device_info = device_info(coordinator)

    def value_in(self, data: DeviceData) -> Any:
        v = data.values.get(self.function.id)
        if self.n is None:
            return v
        return v[self.n - 1] if isinstance(v, tuple) and self.n <= len(v) else None

    @property
    def value(self) -> Any:
        return self.value_in(self.coordinator.data)

    async def send(self, value: float | int | bool, settled: Callable[[DeviceData], bool] | None = None) -> None:
        await self.coordinator.async_command(Command(self.function.id, value, self.n), settled)


class FunctionNumber(FunctionEntity, NumberEntity):
    def __init__(self, coordinator: StarpointCoordinator, function: Function, n: int | None = None) -> None:
        super().__init__(coordinator, function, n)
        # The range comes from the model's entry (or the function's default), never from the device.
        if function.min is not None:
            self._attr_native_min_value = function.min
        if function.max is not None:
            self._attr_native_max_value = function.max
        if function.step is not None:
            self._attr_native_step = function.step
        self._attr_native_unit_of_measurement = function.unit
        self._attr_mode = NumberMode.SLIDER if function.slider else NumberMode.AUTO

    @property
    def native_value(self) -> float | None:
        return self.value

    async def async_set_native_value(self, value: float) -> None:
        await self.send(value)


class FunctionSwitch(FunctionEntity, SwitchEntity):
    def is_on_in(self, data: DeviceData) -> bool | None:
        v = self.value_in(data)
        if v is None:
            return None
        if self.function.id == "standby":
            # Shown on while in standby and not shut down (a shut-down device is also in standby)
            return v and not data.values.get("shutdown", False)
        return v

    @property
    def is_on(self) -> bool | None:
        return self.is_on_in(self.coordinator.data)

    def _settled(self, on: bool) -> Callable[[DeviceData], bool] | None:
        if not self.function.settles:
            return None
        return lambda d: self.is_on_in(d) == on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.send(True, self._settled(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.send(False, self._settled(False))


class FunctionSelect(FunctionEntity, SelectEntity):
    """A select whose value is an option's index: fixed options, or as many as the device lists."""

    def __init__(self, coordinator: StarpointCoordinator, function: Function, n: int | None = None) -> None:
        super().__init__(coordinator, function, n)
        if function.listed_option is not None:
            count = coordinator.data.options.get(function.id, 0)
            self._attr_options = [function.listed_option.format(n=i) for i in range(1, count + 1)]
        else:
            self._attr_options = list(function.options)

    @property
    def current_option(self) -> str | None:
        i = self.value
        return self._attr_options[i] if isinstance(i, int) and 0 <= i < len(self._attr_options) else None

    async def async_select_option(self, option: str) -> None:
        await self.send(self._attr_options.index(option))


class FunctionSensor(FunctionEntity, SensorEntity):
    @property
    def native_value(self) -> str | None:
        v = self.value
        return self.function.empty if v is None else v


class FunctionBinarySensor(FunctionEntity, BinarySensorEntity):
    @property
    def is_on(self) -> bool | None:
        return self.value


_CLASSES: dict[str, tuple[Platform, type[FunctionEntity]]] = {
    NUMBER: (Platform.NUMBER, FunctionNumber),
    SWITCH: (Platform.SWITCH, FunctionSwitch),
    SELECT: (Platform.SELECT, FunctionSelect),
    SENSOR: (Platform.SENSOR, FunctionSensor),
    BINARY_SENSOR: (Platform.BINARY_SENSOR, FunctionBinarySensor),
}


def build_entities(coordinator: StarpointCoordinator) -> dict[Platform, list[Entity]]:
    """The entities of the functions the device's first replies carry, as its model shows them."""
    data = coordinator.data
    out: dict[Platform, list[Entity]] = {}
    for function in coordinator.model.shown.values():
        value = data.values.get(function.id, ...)
        if value is ...:
            continue
        if function.listed_option is not None and not data.options.get(function.id):
            continue
        platform, cls = _CLASSES[function.platform]
        items = range(1, len(value) + 1) if function.numbered else (None,)
        out.setdefault(platform, []).extend(cls(coordinator, function, n) for n in items)
    return {p: e for p, e in out.items() if e}


def add_model_entities(
    entry: StarpointConfigEntry, platform: Platform, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """A platform's set-up: the entities of this platform built at the entry's set-up."""
    async_add_entities(entry.runtime_data.entities.get(platform, ()))
