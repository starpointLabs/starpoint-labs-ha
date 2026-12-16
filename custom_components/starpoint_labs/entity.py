"""The entities: one class per entity type, for any function of any model. No class belongs to one product.

At each set-up of an entry the device's first status and state decide which functions it gets: those whose
values its replies carry; a numbered function once per item listed, a select with listed options only when the
list has items, one with fixed options only when its model gives some. Nothing appears or disappears until the entry
is set up again, but for the options of a select that the device offers by what it reports (a source it has): those
follow each reply.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, MANUFACTURER
from .coordinator import DeviceData, StarpointConfigEntry, StarpointCoordinator
from .device import BUFFERING, IDLE, PAUSED, PLAYING, SEARCHING, Command, PlayerInfo, StateInfo
from .functions import BINARY_SENSOR, MEDIA_PLAYER, NUMBER, SELECT, SENSOR, SWITCH, Function

_LOGGER = logging.getLogger(__name__)


def device_info(coordinator: StarpointCoordinator) -> DeviceInfo:
    """The device as Home Assistant shows it: the product's own name when it reports one, else the registry's
    display name, else the model as reported; the reported model as model ID; the device ID as serial number.

    Built in one call with keywords, never read or set as a dict: ``DeviceInfo`` is a TypedDict up to Home Assistant
    2026.10 and a dataclass from 2026.11, whose dict-style access is deprecated from 2026.12. The serial number only
    when the device reports an ID (not set, rather than set to nothing, so the registry keeps what it has)."""
    data = coordinator.data
    shown = coordinator.shown_name
    serial = {"serial_number": data.state.device_id} if data.state.device_id else {}
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.config_entry.entry_id)},
        name=shown,
        manufacturer=MANUFACTURER,
        model=shown,
        model_id=data.state.model or coordinator.model.name,
        sw_version=data.state.firmware,
        configuration_url=f"{coordinator.device.base_url}/",
        **serial,
    )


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


def offered_options(data: DeviceData, function_id: str, options: Sequence[str]) -> list[str]:
    """A select's options the device offers now: all, unless its reply offers only some (a source it has)."""
    offered = data.offered.get(function_id)
    return [o for i, o in enumerate(options) if offered is None or i in offered]


def option_in(data: DeviceData, function_id: str, options: Sequence[str], i: Any) -> tuple[str | None, bool]:
    """The option at index ``i`` if the device offers it now, and whether ``i`` is an option it does not offer."""
    if not isinstance(i, int) or not 0 <= i < len(options):
        return None, False
    offered = data.offered.get(function_id)
    if offered is not None and i not in offered:
        return None, True
    return options[i], False


class FunctionSelect(FunctionEntity, SelectEntity):
    """A select whose value is an option's index: fixed options (of which the device may offer only some, by what it
    reports), or as many as the device lists."""

    def __init__(self, coordinator: StarpointCoordinator, function: Function, n: int | None = None) -> None:
        super().__init__(coordinator, function, n)
        if function.listed_option is not None:
            count = coordinator.data.options.get(function.id, 0)
            self._all_options = [function.listed_option.format(n=i) for i in range(1, count + 1)]
        else:
            self._all_options = list(function.options)
        self._not_offered_logged = False

    @property
    def options(self) -> list[str]:
        return offered_options(self.coordinator.data, self.function.id, self._all_options)

    @property
    def current_option(self) -> str | None:
        option, not_offered = option_in(self.coordinator.data, self.function.id, self._all_options, self.value)
        if not_offered and not self._not_offered_logged:
            # The device reports an option it does not offer (USB chosen on a firmware whose state has no USB
            # part): shown as unknown. Logged once.
            self._not_offered_logged = True
            _LOGGER.warning(
                "%s: the device reports %r, which it does not offer now; shown as unknown",
                self.entity_id,
                self._all_options[self.value],
            )
        return option

    async def async_select_option(self, option: str) -> None:
        await self.send(self._all_options.index(option))


class FunctionSensor(FunctionEntity, SensorEntity):
    """A text the device words, or one of a function's fixed states (an enum sensor, so that automations are offered
    the states), with the device's own words for why as an attribute while it gives some."""

    def __init__(self, coordinator: StarpointCoordinator, function: Function, n: int | None = None) -> None:
        super().__init__(coordinator, function, n)
        if function.options:
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(function.options)

    def _state(self) -> tuple[str | None, str | None]:
        """A sensor with fixed states: the state's key and the device's reason; (None, None) for a state this
        version does not know (shown as unknown, with no reason)."""
        v = self.value
        if not isinstance(v, StateInfo) or v.state is None or not 0 <= v.state < len(self.function.options):
            return None, None
        return self.function.options[v.state], v.reason

    @property
    def native_value(self) -> str | None:
        if self.function.options:
            return self._state()[0]
        v = self.value
        return self.function.empty if v is None else v

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.function.reason is None:
            return None
        reason = self._state()[1]
        return {self.function.reason: reason} if reason is not None else None


class FunctionBinarySensor(FunctionEntity, BinarySensorEntity):
    @property
    def is_on(self) -> bool | None:
        return self.value


# A player's state as Home Assistant shows it (off: the device is in standby or shut down)
_PLAYER_STATES = {
    PLAYING: MediaPlayerState.PLAYING,
    PAUSED: MediaPlayerState.PAUSED,
    BUFFERING: MediaPlayerState.BUFFERING,
    IDLE: MediaPlayerState.IDLE,
    SEARCHING: MediaPlayerState.IDLE,
}
_RUNNING = (PLAYING, PAUSED, BUFFERING)  # a track is loaded: its position means something
# A position read again that is within this of what was counted on is not taken: Home Assistant counts on from the
# time stamp, and taking every read would only write the same position again.
POSITION_SLACK = 1.5  # s
_BASE_FEATURES = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
)


def _player_in(data: DeviceData, function_id: str) -> PlayerInfo | None:
    p = data.values.get(function_id)
    return p if isinstance(p, PlayerInfo) else None


class FunctionMediaPlayer(FunctionEntity, MediaPlayerEntity):
    """A device's media player: what plays, its position and cover, its source; play, pause, stop, next, previous,
    seek and select source. No volume, mute, on or off: those are entities of their own (``volume``, ``mute``,
    ``standby``, ``shutdown``), so an automation's "volume to 100 %" can never reach a loudspeaker's top level.

    Shown off while the device is in standby or shut down. Play never pauses, pause never plays: where the device says
    it has a play and a pause that each do only that, they are sent as they are, with no read first; elsewhere (the
    device may have one toggle for both) only when the player's state makes them right.
    """

    _attr_media_content_type = MediaType.MUSIC
    _attr_media_image_remotely_accessible = False  # Home Assistant fetches the cover itself (a local address)

    def __init__(self, coordinator: StarpointCoordinator, function: Function, n: int | None = None) -> None:
        super().__init__(coordinator, function, n)
        # The source, when the device has the function: its options (those the device offers) are the source list
        source = coordinator.model.shown.get("source")
        has_source = source is not None and source.options and "source" in coordinator.data.values
        self._source: Function | None = source if has_source else None
        self._seen: PlayerInfo | None = None  # the last player's part taken in
        self._position: tuple[float, datetime] | None = None
        self._take(self.player)

    @property
    def player(self) -> PlayerInfo | None:
        return _player_in(self.coordinator.data, self.function.id)

    @callback
    def _handle_coordinator_update(self) -> None:
        self._take(self.player)
        super()._handle_coordinator_update()

    def _take(self, p: PlayerInfo | None) -> None:
        """A part read: its position, with the time it was read, unless it only goes on as counted."""
        if p == self._seen:
            return  # the same reading (the data changed elsewhere): its position is as old as it was
        before, self._seen = self._seen, p
        if p is None or p.state not in _RUNNING or p.position is None:
            self._position = None
            return
        now = dt_util.utcnow()
        if before is not None and self._position is not None and before.state == p.state:
            same_track = (before.title, before.artist, before.album, before.duration) == (
                p.title,
                p.artist,
                p.album,
                p.duration,
            )
            pos, at = self._position
            counted = pos + ((now - at).total_seconds() if p.state == PLAYING else 0.0)
            if same_track and abs(p.position - counted) <= POSITION_SLACK:
                return
        self._position = (p.position, now)

    @property
    def available(self) -> bool:
        return super().available and self.player is not None

    @property
    def state(self) -> MediaPlayerState | None:
        values = self.coordinator.data.values
        if values.get("standby") or values.get("shutdown"):
            return MediaPlayerState.OFF
        p = self.player
        return _PLAYER_STATES.get(p.state) if p is not None and p.state is not None else None

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = _BASE_FEATURES
        p = self.player
        if p is not None and p.seekable:
            features |= MediaPlayerEntityFeature.SEEK
        if self._source is not None:
            features |= MediaPlayerEntityFeature.SELECT_SOURCE
        return features

    @property
    def media_title(self) -> str | None:
        p = self.player
        return p.title if p is not None else None

    @property
    def media_artist(self) -> str | None:
        p = self.player
        return p.artist if p is not None else None

    @property
    def media_album_name(self) -> str | None:
        p = self.player
        return p.album if p is not None else None

    @property
    def media_duration(self) -> int | None:
        p = self.player
        return round(p.duration) if p is not None and p.duration is not None else None

    @property
    def media_position(self) -> int | None:
        return round(self._position[0]) if self._position is not None else None

    @property
    def media_position_updated_at(self) -> datetime | None:
        return self._position[1] if self._position is not None else None

    @property
    def media_image_url(self) -> str | None:
        p = self.player
        return p.cover if p is not None else None

    @property
    def source_list(self) -> list[str] | None:
        if self._source is None:
            return None
        return offered_options(self.coordinator.data, self._source.id, self._source.options)

    @property
    def source(self) -> str | None:
        if self._source is None:
            return None
        data = self.coordinator.data
        return option_in(data, self._source.id, self._source.options, data.values.get(self._source.id))[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        p = self.player
        return {"controller": p.controller} if p is not None else None

    async def _action(
        self,
        action: str,
        value: float = 0,
        allowed: Callable[[PlayerInfo], bool] | None = None,
        plain: bool = False,
    ) -> None:
        def ok(data: DeviceData) -> bool:
            p = _player_in(data, self.function.id)
            return p is not None and allowed is not None and allowed(p)

        await self.coordinator.async_command(
            Command(self.function.id, value, action=action, plain=plain), allowed=ok if allowed is not None else None
        )

    def _plain(self) -> bool:
        p = self.player
        return p is not None and p.plain_play_pause

    async def async_media_play(self) -> None:
        if self._plain():
            await self._action("play", plain=True)  # the device's own play: it never pauses
            return
        # Only from paused, or from idle where play starts something: the device's play may be its pause too
        await self._action("play", allowed=lambda p: p.state == PAUSED or (p.state == IDLE and p.play_from_idle))

    async def async_media_pause(self) -> None:
        if self._plain():
            await self._action("pause", plain=True)  # the device's own pause: it never plays
            return
        await self._action("pause", allowed=lambda p: p.state in (PLAYING, BUFFERING))

    async def async_media_stop(self) -> None:
        await self._action("stop")

    async def async_media_next_track(self) -> None:
        await self._action("next")

    async def async_media_previous_track(self) -> None:
        await self._action("previous")

    async def async_media_seek(self, position: float) -> None:
        await self._action("seek", float(position))

    async def async_select_source(self, source: str) -> None:
        if self._source is None or source not in (self.source_list or ()):
            raise ValueError(f"no source {source!r}")
        await self.coordinator.async_command(Command(self._source.id, self._source.options.index(source)))


_CLASSES: dict[str, tuple[Platform, type[FunctionEntity]]] = {
    NUMBER: (Platform.NUMBER, FunctionNumber),
    SWITCH: (Platform.SWITCH, FunctionSwitch),
    SELECT: (Platform.SELECT, FunctionSelect),
    SENSOR: (Platform.SENSOR, FunctionSensor),
    BINARY_SENSOR: (Platform.BINARY_SENSOR, FunctionBinarySensor),
    MEDIA_PLAYER: (Platform.MEDIA_PLAYER, FunctionMediaPlayer),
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
        if function.platform == SELECT and function.listed_option is None and not function.options:
            continue  # a select with fixed options its model does not give
        platform, cls = _CLASSES[function.platform]
        items = range(1, len(value) + 1) if function.numbered else (None,)
        out.setdefault(platform, []).extend(cls(coordinator, function, n) for n in items)
    return {p: e for p, e in out.items() if e}


def add_model_entities(
    entry: StarpointConfigEntry, platform: Platform, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """A platform's set-up: the entities of this platform built at the entry's set-up."""
    async_add_entities(entry.runtime_data.entities.get(platform, ()))
