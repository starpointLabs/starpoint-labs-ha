"""Diagnostics: the last state and status replies, with nothing private in them, and how the device is followed."""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import SCAN_INTERVAL
from .coordinator import StarpointConfigEntry

# The host can be a name that identifies the owner's network; the protocol names its own private keys.
TO_REDACT = {CONF_HOST, "unique_id"}


def _hidden(raw: Mapping[str, Any], paths: Iterable[str]) -> dict[str, Any]:
    """A copy of a reply with the value at each of these dotted paths redacted (an address on the owner's network)."""
    out = copy.deepcopy(dict(raw))
    for path in paths:
        *parents, last = path.split(".")
        where: Any = out
        for part in parents:
            where = where.get(part) if isinstance(where, dict) else None
        if isinstance(where, dict) and last in where:
            where[last] = REDACTED
    return out


def _counted(raw: Mapping[str, Any], paths: Iterable[str]) -> dict[str, Any]:
    """A copy of a reply with each list at these dotted paths replaced by its length (learned remote codes)."""
    out = copy.deepcopy(dict(raw))
    for path in paths:
        *parents, last = path.split(".")
        where: Any = out
        for part in parents:
            where = where.get(part) if isinstance(where, dict) else None
        if isinstance(where, dict) and isinstance(where.get(last), list):
            where[last] = len(where[last])
    return out


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: StarpointConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data.coordinator
    data = coordinator.data
    device = coordinator.device
    redact = TO_REDACT | device.private_keys
    counted = getattr(device, "counted_keys", frozenset())
    hidden = getattr(device, "private_paths", frozenset())
    return {
        "entry": async_redact_data({"unique_id": entry.unique_id, **entry.data}, redact),
        "model": entry.runtime_data.model.name,
        "protocol": entry.runtime_data.model.protocol.name,
        "push": {
            # "waiting": a wait is out on the device (push); "polling": the status every interval_s seconds
            "by": "waiting" if coordinator.waiting else "polling",
            # since when it is waited on, or polled for the present reason (UTC)
            "since": coordinator.since.isoformat(),
            # why it is polled: not_started, no_push_offered, not_found (404), no_room, device_busy, device_away,
            # bad_reply, unexpected_error, another_unit, newer_interface, task_ended; None while waited on
            "why_polled": coordinator.why_polled,
            "push_offered": coordinator.push_offered,
            "interval_s": SCAN_INTERVAL.total_seconds(),
            "last_update_success": coordinator.last_update_success,
            "state_reads": coordinator.state_reads,
            # how many times the player's part was read alone (only when its revision moved, and after an action)
            "part_reads": coordinator.part_reads,
            # how each wait ended: now, changed, timed_out, no_room, restarting (the device's answers); no_push
            # (404), busy, lost (no answer), bad_reply, state_failed, unexpected (an error nobody expected)
            "wait_ends": dict(coordinator.wait_ends),
            # replies dropped because a newer read was shown while they waited
            "replies_dropped": coordinator.replies_dropped,
            # the kind (class name) of the last error nobody expected; never its text, which could hold an address
            "last_unexpected_error": coordinator.last_unexpected,
        },
        "last_state": async_redact_data(_hidden(_counted(data.state.raw, counted), hidden), redact) if data else None,
        "last_status": async_redact_data(dict(data.status.raw), redact) if data else None,
        # the player's part as last read alone (None: the state's is the newest)
        "last_part": async_redact_data(_hidden(data.part.raw, hidden), redact) if data and data.part else None,
    }
