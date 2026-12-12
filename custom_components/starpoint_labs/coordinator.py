"""One update coordinator per device.

With push (a device that offers waiting for a change, ``device.WaitingDevice``): one task per entry waits on the
device, and each answer is shown at once; the regular poll is off while a wait is out. Without it, or whenever
waiting is not possible: the cheap status every few seconds, as before. In both, the full state is read only
when the revision changed, and at once after a command. A device with a part that changes on its own (a player,
``device.PartDevice``) has that part read alone only when its revision in a status moved, and once after an action
on it: never on a timer.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    PUSH_MARGIN,
    PUSH_NO_ROOM,
    PUSH_NOT_FOUND_RETRY,
    PUSH_RETRY,
    PUSH_UNEXPECTED_MAX,
    SCAN_INTERVAL,
    SETTLE_DELAY,
    SETTLE_TRIES,
)
from .device import (
    AnotherDeviceError,
    Command,
    Device,
    DeviceBadReplyError,
    DeviceBusyError,
    DeviceError,
    DeviceNoPushError,
    DeviceOfflineError,
    DeviceReading,
    DeviceRefusedError,
    DeviceUnsupportedError,
    PartDevice,
    WaitEnd,
    WaitingDevice,
)
from .functions import FUNCTIONS, convert

if TYPE_CHECKING:
    from .models import Model

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeviceData:
    """The last full state and the last status (and the part read alone since that state, if any), and every
    function's value from them."""

    state: DeviceReading
    status: DeviceReading
    values: Mapping[str, Any]  # function -> its value (a tuple for a numbered function)
    options: Mapping[str, int]  # a select whose options the device lists: how many
    part: DeviceReading | None = None  # the part's own reply, newer than the state; None: the state's part holds
    # A select whose options depend on the reply: the options offered now (index from 0); not in it: all
    offered: Mapping[str, frozenset[int]] = field(default_factory=dict)

    @classmethod
    def of(cls, state: DeviceReading, status: DeviceReading, part: DeviceReading | None = None) -> DeviceData:
        """Raises DeviceBadReplyError when a value is not what its function holds."""
        raws: dict[str, Any] = dict(state.values)
        offered: dict[str, frozenset[int]] = dict(state.offered)
        if part is not None:
            for fid in part.part:
                raws.pop(fid, None)  # the part's reply speaks for these: one it lacks is gone
                offered.pop(fid, None)
            raws.update(part.values)
            offered.update(part.offered)
        raws.update(status.values)
        offered.update(status.offered)
        values: dict[str, Any] = {}
        for fid, raw in raws.items():
            try:
                values[fid] = convert(FUNCTIONS[fid], raw)
            except (TypeError, ValueError) as err:
                raise DeviceBadReplyError(f"{fid}: {err}") from err
        return cls(
            state=state,
            status=status,
            values=values,
            options={**state.options, **status.options},
            part=part,
            offered=offered,
        )

    @property
    def part_revision(self) -> int | None:
        """The revision of the part as held (its own reply's, else the state's)."""
        return (self.part or self.state).part_revision

    @property
    def part_stale(self) -> bool:
        """The last status shows a newer part than the one held."""
        seen = self.status.part_revision
        return seen is not None and seen != self.part_revision

    @property
    def product(self) -> str | None:
        return self.state.product


def newer_api_issue_id(entry_id: str) -> str:
    """The Repairs notice for a device whose interface is newer than this integration knows: one per entry."""
    return f"newer_api_{entry_id}"


def another_device_issue_id(entry_id: str) -> str:
    """The Repairs notice for another unit answering at the entry's address: one per entry."""
    return f"another_device_{entry_id}"


class StarpointCoordinator(DataUpdateCoordinator[DeviceData]):
    """Keeps one device's data: waited on when the device offers it, else polled."""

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
        self.part_reads = 0  # how many times the part (the player) was read alone (diagnostics)
        self._part_wanted = False  # a state carried a part function: its part is read when its revision moves
        # The last state of a unit that is not the entry's, while it answers at the address (else None)
        self._another: DeviceReading | None = None
        # Push
        self.waiting = False  # a wait is out or its answer is being taken in: the regular poll is off
        # Why the device is polled now (None while it is waited on), and since when it is waited on or polled for
        # that reason (diagnostics). The reasons: not_started (set-up, before the first wait), no_push_offered,
        # not_found (404), no_room, device_busy, device_away, bad_reply, unexpected_error, another_unit,
        # newer_interface, task_ended.
        self.why_polled: str | None = "not_started"
        self.since = dt_util.utcnow()
        self.wait_ends: Counter[str] = Counter()  # how each wait ended (diagnostics)
        self._force_state = False  # the device was away: the next read takes the full state too
        # A command's read, a poll's or a wait's: one at a time, so one change is read once, and in order
        self._reading = asyncio.Lock()
        self._status_reads = 0  # status reads finished: a wait's reply older than the last one is not shown
        self.replies_dropped = 0  # waits' replies dropped for that (diagnostics)
        self._waiter: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()  # the data changed: the waiting task looks again whether it can wait
        # Errors nobody expected while waiting: the last one's kind (diagnostics), how many in a row (the pause
        # grows), and the kinds logged already with their traceback (each once)
        self.last_unexpected: str | None = None
        self._unexpected_in_a_row = 0
        self._unexpected_logged: set[str] = set()

    @property
    def shown_name(self) -> str:
        """The device's name: the product it reports, else the model's display name."""
        return (self.data.product if self.data else None) or self.model.display_name

    @property
    def _names(self) -> dict[str, str]:
        return {"name": self.shown_name}

    async def _with_state(
        self, prev: DeviceData | None, status: DeviceReading, force_state: bool, force_part: bool = False
    ) -> DeviceData:
        """The status with the state it belongs to: read again when the revision is not the last one seen. The
        part alone (a player) when its revision in the status is not the one held, the state not read now (it
        carries the part), and the device has the part; ``force_part``: then whatever its revision.

        While another unit answers (``_another``), its state is read again only when its revision changed (or the
        device was away): the check of the device ID costs no request of its own."""
        another = self._another
        if another is not None:
            if not (force_state or self._force_state) and status.revision == another.revision:
                raise self._another_error(another)
            force_state = True
        if force_state or self._force_state or prev is None or status.revision != prev.state.revision:
            state = await self.device.read_state()
            self.state_reads += 1
            self._force_state = False
            self._check_device(state)
            if isinstance(self.device, PartDevice) and self.device.part_functions & set(state.values):
                self._part_wanted = True
            return DeviceData.of(state, status)
        state = prev.state
        part = prev.part
        held = (part or state).part_revision
        moved = status.part_revision is not None and status.part_revision != held
        if self._part_wanted and isinstance(self.device, PartDevice) and (moved or force_part):
            part = await self.device.read_part()
            self.part_reads += 1
        return DeviceData.of(state, status, part)

    # ------------------------------------------------------------------------------------ another unit
    @property
    def stored_device_id(self) -> str | None:
        """The entry's device ID: its unique ID, when that is a device ID (the firmware reported one when the entry
        was made, or since). None for an entry made before (its unique ID is the host): not checked."""
        unique_id = self.config_entry.unique_id
        if unique_id and self.model.protocol.is_device_id(unique_id):
            return unique_id.lower()
        return None

    def _another_error(self, state: DeviceReading) -> AnotherDeviceError:
        return AnotherDeviceError(self.stored_device_id or "", state.device_id.lower())

    def _check_device(self, state: DeviceReading) -> None:
        """Every state read: a unit that reports another device ID than the entry's is not the entry's device
        (raises AnotherDeviceError, with a notice in Repairs). The entry's device again: the notice goes."""
        expected = self.stored_device_id
        found = state.device_id.lower()
        if expected and found and found != expected:
            self._another = state
            err = self._another_error(state)
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                another_device_issue_id(self.config_entry.entry_id),
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="another_device",
                translation_placeholders=self._another_names(err),
            )
            raise err
        if self._another is not None:
            self._another = None
            self.async_device_known()

    def _another_names(self, err: AnotherDeviceError) -> dict[str, str]:
        return {"name": self.config_entry.title, "expected": err.expected[-4:].upper(), "found": err.found[-4:].upper()}

    @callback
    def async_device_known(self) -> None:
        """The entry's own device answers (at set-up, or again after another unit): its notice goes."""
        ir.async_delete_issue(self.hass, DOMAIN, another_device_issue_id(self.config_entry.entry_id))

    async def _read(self, prev: DeviceData | None, force_state: bool = False, force_part: bool = False) -> DeviceData:
        status = await self.device.read_status()
        self._status_reads += 1
        return await self._with_state(prev, status, force_state, force_part)

    def _was_away(self) -> None:
        """The device went away (or said it restarts): it may come back with other firmware, or be another unit,
        so its state is read again."""
        self._force_state = True

    @property
    def _issue_id(self) -> str:
        return newer_api_issue_id(self.config_entry.entry_id)

    @callback
    def _newer_api_seen(self, err: DeviceUnsupportedError) -> None:
        """The device reports an interface version newer than this integration knows, while the entry runs (a
        firmware update under it): a notice in Repairs to update the integration. Kept across restarts; removed
        by ``async_api_known`` once the integration knows that version, or with the entry (``async_remove_entry``:
        Home Assistant 2026.2.3 cannot tie an issue to an entry)."""
        if err.api is None:
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key="newer_api",
            translation_placeholders={
                "name": self.config_entry.title,
                "api": str(err.api),
                "known": str(err.known),
            },
        )

    @callback
    def async_api_known(self) -> None:
        """The device's interface version is one this integration knows (at set-up, or after a refresh that
        follows the notice): the notice goes."""
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    async def _async_update_data(self) -> DeviceData:
        try:
            async with self._reading:
                data = await self._read(self.data)
        except DeviceUnsupportedError as err:
            self._newer_api_seen(err)
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key="unsupported", translation_placeholders={"model": err.model}
            ) from err
        except AnotherDeviceError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="another_device",
                translation_placeholders=self._another_names(err),
            ) from err
        except DeviceOfflineError as err:
            self._was_away()
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="offline", translation_placeholders=self._names
            ) from err
        except DeviceBusyError as err:
            self._was_away()
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="busy", translation_placeholders=self._names
            ) from err
        except DeviceError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="bad_reply",
                translation_placeholders={**self._names, "error": str(err)},
            ) from err
        if self.data is not None and not self.last_update_success:
            self.async_api_known()  # back from a failure, perhaps the newer version: known again
        return data

    async def async_command(
        self,
        command: Command,
        settled: Callable[[DeviceData], bool] | None = None,
        allowed: Callable[[DeviceData], bool] | None = None,
    ) -> None:
        """Send a command, then read the state again so entities show what the device has, not what was asked.

        ``settled`` is for commands the device's main loop carries out a moment later (standby, shutdown): the
        state is read again, a few times, until it holds. A wait answered meanwhile finds that the data moved on
        while its reply waited (``_reading``): the reply is dropped, and nothing is read for it.

        ``allowed`` is for a command that toggles on the device (a player's play / pause): it is sent only when the
        data, read again first where it may be old, makes it right. Read again: the status when the device is
        polled (it may be seconds old), and the part when the status shows a newer part than the one held.

        An action (``command.action``, a player's) does not change the state's revision on the device: afterwards
        the status and the part are read, the state only if its revision moved.
        """
        async with self._reading:
            if self._another is not None:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="another_device",
                    translation_placeholders=self._another_names(self._another_error(self._another)),
                )
            if allowed is not None:
                data = await self._fresh_for(allowed)
                if data is not self.data:
                    self.async_set_updated_data(data)
                if not allowed(data):
                    return  # the device is already where the command would take it, or it would do the opposite
            data = await self._command(command, settled)
        if data is None:
            # The command went through; the next poll or wait shows the result (or the device going away).
            await self.async_request_refresh()
            return
        self.async_set_updated_data(data)

    async def _fresh_for(self, allowed: Callable[[DeviceData], bool]) -> DeviceData:
        """The data a toggling command is decided on (``async_command``)."""
        data = self.data
        try:
            if data is None or not self.waiting:
                return await self._read(data)
            if data.part_stale:
                return await self._with_state(data, data.status, force_state=False, force_part=True)
        except DeviceError as err:
            raise self._command_error(err) from err
        return data

    def _command_error(self, err: DeviceError) -> HomeAssistantError:
        """A device's error, as the user reads it when a command fails."""
        if isinstance(err, DeviceRefusedError):
            if err.shut_down:
                return HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="shut_down", translation_placeholders=self._names
                )
            return HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="refused",
                translation_placeholders={**self._names, "reason": err.reason},
            )
        if isinstance(err, DeviceOfflineError):
            return HomeAssistantError(
                translation_domain=DOMAIN, translation_key="offline", translation_placeholders=self._names
            )
        if isinstance(err, DeviceBusyError):
            return HomeAssistantError(
                translation_domain=DOMAIN, translation_key="busy", translation_placeholders=self._names
            )
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="bad_reply",
            translation_placeholders={**self._names, "error": str(err)},
        )

    async def _command(self, command: Command, settled: Callable[[DeviceData], bool] | None) -> DeviceData | None:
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
            if command.action is not None:
                return await self._read(self.data, force_part=True)  # the status; the part, or the state if r moved
            data = await self._read(self.data, force_state=True)
            for _ in range(SETTLE_TRIES if settled is not None else 0):
                if settled is not None and settled(data):
                    break
                await asyncio.sleep(SETTLE_DELAY)
                data = await self._read(data)
        except DeviceError:
            return None
        return data

    # ------------------------------------------------------------------------------------------------ push
    @property
    def push_offered(self) -> bool:
        """The device can be waited on: its protocol has waiting, its last state gave the longest hold and its
        status a tag, and no other unit answers in its place."""
        data = self.data
        return (
            isinstance(self.device, WaitingDevice)
            and self._another is None
            and data is not None
            and data.state.hold is not None
            and data.status.token is not None
        )

    @callback
    def async_start_push(self) -> None:
        """At set-up: the entry's waiting task. It ends, and closes its connection, when the entry is unloaded
        or reloaded (``async_shutdown``) and when Home Assistant stops."""
        if not isinstance(self.device, WaitingDevice) or self._waiter is not None:
            return
        entry = self.config_entry
        entry.async_on_unload(self.async_add_listener(self._wake.set))
        entry.async_on_unload(self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._on_stop))
        # A task of its own, not one of Home Assistant's background tasks: it never ends by itself, and those are
        # awaited by "wait for everything to settle". It is ended here, on unload and at the stop event.
        self._waiter = asyncio.get_running_loop().create_task(
            self._wait_loop(), name=f"{DOMAIN} {self.device.host} wait"
        )
        self._waiter.add_done_callback(self._waiter_done)

    @callback
    def _waiter_done(self, task: asyncio.Task[None]) -> None:
        """The waiting task ended. Stopped on purpose (unload, reload, Home Assistant stopping): nothing to do.
        Otherwise it ended by a fault that its own catch did not hold: the poll is switched on, so the entities
        follow the device and show when it goes away. The poll is never off while no task is waiting."""
        if task is not self._waiter:
            return  # async_stop_push took it out first
        self._waiter = None
        if task.cancelled():
            _LOGGER.warning("%s: the waiting task was cancelled; the device is polled from now on", self.device.host)
        else:
            err = task.exception()
            self.last_unexpected = type(err).__name__ if err is not None else "ended"
            _LOGGER.error(
                "%s: the waiting task ended; the device is polled from now on",
                self.device.host,
                exc_info=(type(err), err, err.__traceback__) if err is not None else None,
            )
        self._poll("task_ended")

    async def _on_stop(self, _event: Event) -> None:
        await self.async_stop_push()

    async def async_stop_push(self) -> None:
        """End the waiting task: cancelling it closes its connection to the device."""
        task, self._waiter = self._waiter, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def async_shutdown(self) -> None:
        await self.async_stop_push()
        await super().async_shutdown()

    def _poll(self, why: str) -> None:
        """Waiting is not possible now, for this reason: the regular poll runs."""
        if self.waiting or self.why_polled != why:
            self.since = dt_util.utcnow()
        self.waiting = False
        self.why_polled = why
        if self.update_interval != SCAN_INTERVAL:
            self.update_interval = SCAN_INTERVAL
            if not self._shutdown_requested:
                self._schedule_refresh()

    def _no_poll(self) -> None:
        """A wait is out: the regular poll stops (the wait's answer, at the latest after the device's longest
        hold, keeps the data current and shows a device that went away)."""
        if not self.waiting:
            self.since = dt_util.utcnow()
        self.waiting = True
        self.why_polled = None
        self.update_interval = None
        self._async_unsub_refresh()

    async def _wait_loop(self) -> None:
        """Wait, take the answer in, wait again; poll whenever waiting is not possible. Never ends by an error:
        whatever is raised (but a cancel, which is how it is stopped) is logged, the poll comes back, and waiting
        is tried again after a pause."""
        delay = 0.0
        while True:
            try:
                if delay:
                    await asyncio.sleep(delay)  # polled meanwhile (_poll, by whoever set the delay)
                    delay = 0.0
                if not (self.last_update_success and self.push_offered):
                    self._poll(self._why_not_offered())
                    self._wake.clear()
                    await self._wake.wait()  # the next refresh that changes something
                    continue
                delay = await self._wait_once()
                self._unexpected_in_a_row = 0
            except Exception as err:  # the task must go on, whatever went wrong
                delay = self._unexpected(err)

    def _why_not_offered(self) -> str:
        if self._another is not None:
            return "another_unit"
        if not self.last_update_success:
            return "device_away"
        return "no_push_offered"

    def _unexpected(self, err: Exception) -> float:
        """An error nobody expected, while waiting or taking an answer in: logged with its traceback the first time
        its kind is seen (a fault that repeats does not fill the log), counted, the poll switched on. Returns the
        pause before the next try: PUSH_RETRY, doubled with each one in a row up to PUSH_UNEXPECTED_MAX."""
        kind = type(err).__name__
        self.wait_ends["unexpected"] += 1
        self.last_unexpected = kind
        self._unexpected_in_a_row += 1
        if kind not in self._unexpected_logged:
            self._unexpected_logged.add(kind)
            _LOGGER.error(
                "%s: unexpected error while waiting on the device; it is polled meanwhile, and waited on again later",
                self.device.host,
                exc_info=err,
            )
        else:
            _LOGGER.debug("%s: unexpected error while waiting again (%s)", self.device.host, kind)
        self._poll("unexpected_error")
        return min(PUSH_RETRY * 2 ** (self._unexpected_in_a_row - 1), PUSH_UNEXPECTED_MAX)

    async def _wait_once(self) -> float:
        """One wait and what follows it. Returns 0 to wait again at once, else how many seconds to poll first."""
        data = self.data
        if data is None or data.state.hold is None or data.status.token is None:
            self._poll("no_push_offered")
            return 0.0  # no waiting offered at this moment: the loop polls until it is
        reads = self._status_reads
        self._no_poll()
        try:
            change = await self.device.wait_for_change(data.status.token, data.state.hold + PUSH_MARGIN)
        except DeviceNoPushError:
            # 404, from a device whose state offers waiting (a firmware that is just starting, say): polled, and
            # asked again later. A device whose state does not offer it is not asked at all (push_offered).
            self.wait_ends["no_push"] += 1
            self._poll("not_found")
            return PUSH_NOT_FOUND_RETRY
        except DeviceBusyError:  # 503 (not started) or 500 (no memory)
            self.wait_ends["busy"] += 1
            self._poll("device_busy")
            return PUSH_RETRY
        except DeviceOfflineError as err:  # the connection ended or timed out with no answer
            self.wait_ends["lost"] += 1
            _LOGGER.debug("%s: the wait ended with no answer: %s", self.device.host, err)
            self._poll("device_away")
            await self.async_request_refresh()  # the poll decides whether the device is there
            return PUSH_RETRY
        except DeviceError as err:  # a reply that is not a wait's
            self.wait_ends["bad_reply"] += 1
            _LOGGER.debug("%s: the wait's reply could not be read: %s", self.device.host, err)
            self._poll("bad_reply")
            return PUSH_RETRY
        self.wait_ends[change.end.name.lower()] += 1
        if change.end is WaitEnd.NO_ROOM:
            self._poll("no_room")
            return PUSH_NO_ROOM
        if change.end is WaitEnd.RESTARTING:
            # The connection is closed; the device is away for a few seconds. The poll shows it going and coming
            # back; then waiting starts again from the new state.
            self._was_away()
            self._poll("device_away")
            return PUSH_RETRY
        try:
            async with self._reading:
                if self._status_reads != reads:
                    # Another read finished after this wait was sent (a command's, while its reply waited here):
                    # the reply may be older than what is shown. Dropped; the next wait goes out with the present
                    # tag, and the device answers it at once if anything still differs.
                    self.replies_dropped += 1
                    return 0.0
                new = await self._with_state(self.data, change.status, force_state=False)
                if not self._shutdown_requested and (new != self.data or not self.last_update_success):
                    self.async_set_updated_data(new)
                return 0.0
        except (DeviceUnsupportedError, AnotherDeviceError) as err:
            self._poll("another_unit" if isinstance(err, AnotherDeviceError) else "newer_interface")
            await self.async_request_refresh()  # the poll shows it (and its notice)
            return PUSH_RETRY
        except DeviceError as err:
            self.wait_ends["state_failed"] += 1
            _LOGGER.debug("%s: the state after a wait could not be read: %s", self.device.host, err)
            self._poll("bad_reply")
            await self.async_request_refresh()
            return PUSH_RETRY


@dataclass(frozen=True)
class RuntimeData:
    """What a set-up entry holds: its coordinator, its model and its entities, by platform."""

    coordinator: StarpointCoordinator
    model: Model
    entities: Mapping[Platform, Sequence[Entity]]


type StarpointConfigEntry = ConfigEntry[RuntimeData]
