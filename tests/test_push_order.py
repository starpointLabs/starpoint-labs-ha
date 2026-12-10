"""Replies in order: a wait's reply is never shown over data read after the wait was sent. A reply that had to wait
for the reading lock while the data moved on is dropped, and the next wait goes out with the present tag (the
device answers at once if anything still differs)."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event

from custom_components.starpoint_labs import coordinator as coordinator_module
from tests.fake_preamp import FakePreamp
from tests.test_push import _setup, _waits, until

STANDBY = "switch.dsp_preamp_standby"
INPUT = "sensor.dsp_preamp_spdif_input_sample_rate"
LOCKED = "48 kHz · 24-bit"


async def test_a_reply_behind_a_newer_read_is_dropped(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """A wait held; a standby command, read until it shows (several reads, the reading lock held all along); the
    wait answered in between, with the standby; then the input locks (no new revision), before the command's
    last read. So the wait's reply, taken in after the command's last read, is older than it. The input's
    entity must go from "No signal" to locked once, never back."""
    monkeypatch.setattr(coordinator_module, "PUSH_MARGIN", 0.5)
    monkeypatch.setattr(coordinator_module, "PUSH_RETRY", 0.3)
    monkeypatch.setattr(coordinator_module, "SETTLE_DELAY", 0.4)  # the command's reads at 0, 0.4, 0.8 s
    fake = FakePreamp(firmware="20.08")
    fake.hold_s = 5.0  # one wait held through the whole command
    fake.power_delay = 0.5  # standby takes effect 0.5 s after the command, between its second and third read
    await fake.start()
    try:
        entry = await _setup(hass, fake)
        c = entry.runtime_data.coordinator
        await until(lambda: fake.held == 1)
        seen: list[str] = []
        async_track_state_change_event(hass, [INPUT], lambda event: seen.append(event.data["new_state"].state))
        real_power = fake._power

        def power(what: str, value: int | None) -> None:
            real_power(what, value)  # standby on, r bumped: the held wait is answered with this status
            asyncio.get_running_loop().call_later(0.1, fake.set_spdif, True, LOCKED)  # then the input locks

        fake._power = power  # type: ignore[method-assign]
        waits = len(_waits(fake))
        await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: STANDBY}, blocking=True)
        await until(lambda: fake.held == 1 and len(_waits(fake)) > waits)  # waiting again
        await asyncio.sleep(0.2)
        assert seen == [LOCKED], seen  # never back to the older status
        assert _waits(fake)[-1] == f"/dsp/wait/{fake.tag()}"  # with the present tag
        assert hass.states.get(STANDBY).state == "on"
        assert c.replies_dropped == 1
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await fake.stop()
