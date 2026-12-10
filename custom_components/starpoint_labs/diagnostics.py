"""Diagnostics: the last state and status replies, with nothing private in them."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import SCAN_INTERVAL
from .coordinator import StarpointConfigEntry

# The host can be a name that identifies the owner's network; the protocol names its own private keys.
TO_REDACT = {CONF_HOST, "unique_id"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: StarpointConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data.coordinator
    data = coordinator.data
    redact = TO_REDACT | coordinator.device.private_keys
    return {
        "entry": async_redact_data({"unique_id": entry.unique_id, **entry.data}, redact),
        "model": entry.runtime_data.model.name,
        "protocol": entry.runtime_data.model.protocol.name,
        "updates": {
            # "waiting": a wait is out on the device (push); "polling": the status every interval_s seconds
            "by": "waiting" if coordinator.waiting else "polling",
            "push_offered": coordinator.push_offered,
            "interval_s": SCAN_INTERVAL.total_seconds(),
            "last_update_success": coordinator.last_update_success,
            "state_reads": coordinator.state_reads,
            # how each wait ended: now, changed, timed_out, no_room, restarting (the device's answers); no_push,
            # busy, lost (no answer), bad_reply, state_failed
            "wait_ends": dict(coordinator.wait_ends),
        },
        "last_state": async_redact_data(dict(data.state.raw), redact) if data else None,
        "last_status": async_redact_data(dict(data.status.raw), redact) if data else None,
    }
