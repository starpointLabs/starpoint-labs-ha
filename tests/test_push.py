"""Push: the integration waits on the device (``/dsp/wait``, firmware 20.08 on) and shows each change at once, with
the poll as the fallback. Every ending of a wait (docs/interface.md, section 9), the connection closed on unload,
reload and stop, availability, and what a command costs. The fake preamp holds a wait for well under a second
here, so no test waits 25 s.

Home Assistant's ``async_fire_time_changed`` fires every timer of the event loop, a wait's own time limit
included, so these tests do not use it while a wait is out: ``poll()`` runs the refresh the 3 s timer would."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_HOST,
    CONF_PORT,
    EVENT_HOMEASSISTANT_STOP,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs import coordinator as coordinator_module
from custom_components.starpoint_labs.const import CONF_MODEL, CONF_PROTOCOL, DOMAIN, SCAN_INTERVAL
from custom_components.starpoint_labs.coordinator import StarpointCoordinator
from custom_components.starpoint_labs.diagnostics import async_get_config_entry_diagnostics
from custom_components.starpoint_labs.protocols.dsp_http import DspHttpDevice
from tests.conftest import tick
from tests.fake_preamp import FakePreamp

VOLUME = "number.dsp_preamp_master_volume"
INPUT = "sensor.dsp_preamp_spdif_input_sample_rate"


@pytest.fixture(autouse=True)
def short_times(monkeypatch: pytest.MonkeyPatch) -> None:
    """The integration's waits for the fallback, made short (the device's own hold is short in ``pushed``)."""
    monkeypatch.setattr(coordinator_module, "PUSH_MARGIN", 0.5)
    monkeypatch.setattr(coordinator_module, "PUSH_RETRY", 0.3)
    monkeypatch.setattr(coordinator_module, "PUSH_NO_ROOM", 0.4)


async def until(what: Callable[[], bool], limit: float = 5.0) -> None:
    """Let the event loop run until ``what`` holds."""
    loop = asyncio.get_running_loop()
    end = loop.time() + limit
    while not what():
        assert loop.time() < end, "did not happen in time"
        await asyncio.sleep(0.01)


@pytest.fixture
async def fake20():
    """A preamp on firmware 20.08, which holds a wait for 0.6 s at most."""
    f = FakePreamp(firmware="20.08")
    f.hold_s = 0.6
    await f.start()
    yield f
    await f.stop()


async def _setup(hass: HomeAssistant, fake: FakePreamp) -> MockConfigEntry:
    e = MockConfigEntry(
        domain=DOMAIN,
        title="DSP Preamp (127.0.0.1)",
        data={CONF_HOST: fake.host, CONF_PORT: fake.port, CONF_MODEL: "dsp-preamp", CONF_PROTOCOL: "dsp-http"},
        unique_id="0200005e0001",
    )
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    return e


@pytest.fixture
async def pushed(hass: HomeAssistant, fake20: FakePreamp) -> MockConfigEntry:
    """Set up against 20.08, with its first wait held."""
    e = await _setup(hass, fake20)
    await until(lambda: fake20.held == 1)
    return e


def _coordinator(entry: MockConfigEntry) -> StarpointCoordinator:
    return entry.runtime_data.coordinator


async def poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """The regular poll, as its timer runs it."""
    await _coordinator(entry).async_refresh()
    await hass.async_block_till_done()


def _waits(fake: FakePreamp) -> list[str]:
    return [r for r in fake.requests if r.startswith("/dsp/wait")]


# --------------------------------------------------------------------------------- waiting, and what it costs
async def test_waits_on_a_device_that_offers_it_and_polls_no_more(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    c = _coordinator(pushed)
    assert c.waiting and c.update_interval is None
    assert fake20.requests[:2] == ["/dsp/poll/9", "/dsp/state"]
    assert _waits(fake20)[0] == f"/dsp/wait/{fake20.tag()}"  # the tag from the first status, whole
    assert c._unsub_refresh is None  # no poll is scheduled while waiting works
    await asyncio.sleep(1.5)  # two of the device's holds and more
    assert c.wait_ends["timed_out"] >= 2
    assert fake20.requests.count("/dsp/poll/9") == 1 and c._unsub_refresh is None
    assert fake20.max_held_seen == 1  # one waiting connection, never two


async def test_a_change_elsewhere_shows_at_once(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    """wa 1: the reply's revision is not the last one seen: the state is read, then the next wait goes out."""
    reads = fake20.requests.count("/dsp/state")
    fake20.external_change(mv=-12.5)  # from the page, the front panel or the remote
    await until(lambda: hass.states.get(VOLUME).state == "-12.5")
    assert fake20.requests.count("/dsp/state") == reads + 1
    assert _coordinator(pushed).wait_ends["changed"] == 1
    await until(lambda: fake20.held == 1)  # waiting again, with the new tag
    assert _waits(fake20)[-1] == f"/dsp/wait/{fake20.tag()}"
    assert fake20.requests.count("/dsp/poll/9") == 1


async def test_a_status_change_is_taken_from_the_reply_itself(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    """The input's status changes no revision: the reply carries it, and no state is read."""
    reads = fake20.requests.count("/dsp/state")
    fake20.set_spdif(True, "48 kHz · 24-bit")
    await until(lambda: hass.states.get(INPUT).state == "48 kHz · 24-bit")
    assert hass.states.get("binary_sensor.dsp_preamp_spdif_locked").state == "on"
    assert fake20.requests.count("/dsp/state") == reads
    fake20.external_change(sb=1)  # standby from the front panel: sb comes in the reply
    await until(lambda: hass.states.get("switch.dsp_preamp_standby").state == "on")


async def test_nothing_changed_waits_again_with_the_same_tag(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    """wa 2, after the device's own hold: nothing is read, the same tag is sent again."""
    c = _coordinator(pushed)
    reads = fake20.requests.count("/dsp/state")
    await until(lambda: c.wait_ends["timed_out"] >= 2)
    assert fake20.requests.count("/dsp/state") == reads
    assert len(set(_waits(fake20))) == 1
    assert hass.states.get(VOLUME).state == "-34.5"


async def test_a_tag_that_is_not_the_present_one_is_answered_at_once(hass: HomeAssistant, fake20: FakePreamp) -> None:
    """wa 0: the status changed between the first read and the first wait."""
    real = fake20.poll_json
    first = [True]

    def stale_once(page: int) -> dict:
        out = real(page)
        if page == 9 and first[0]:
            first[0] = False
            out["w"] = "00000000-0"  # the first status carries a tag that is gone by the time the wait comes
        return out

    fake20.poll_json = stale_once  # type: ignore[method-assign]
    entry = await _setup(hass, fake20)
    await until(lambda: fake20.held == 1)
    assert _coordinator(entry).wait_ends["now"] == 1
    assert _waits(fake20) == ["/dsp/wait/00000000-0", f"/dsp/wait/{fake20.tag()}"]


async def test_a_command_reads_its_change_once(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    """The command's own state read, as before; the wait answered for the same change finds it read already.
    Connections at the worst moment: the held wait and the command, two."""
    reads = fake20.requests.count("/dsp/state")
    await hass.services.async_call("number", "set_value", {ATTR_ENTITY_ID: VOLUME, "value": -20.0}, blocking=True)
    assert hass.states.get(VOLUME).state == "-20.0"
    await until(lambda: _coordinator(pushed).wait_ends["changed"] == 1 and fake20.held == 1)
    await asyncio.sleep(0.05)
    assert fake20.requests.count("/dsp/state") == reads + 1
    assert fake20.max_in_flight == 1 and fake20.max_held_seen == 1


# --------------------------------------------------------------------------------- the fallback
async def test_no_room_polls_for_a_while_then_waits_again(hass: HomeAssistant, fake20: FakePreamp) -> None:
    """wa 3: two waits held by other clients. Polled meanwhile; asked again after PUSH_NO_ROOM."""
    fake20.others_held = 2
    entry = await _setup(hass, fake20)
    c = _coordinator(entry)
    await until(lambda: c.wait_ends["no_room"] >= 1)
    assert not c.waiting and c.update_interval == SCAN_INTERVAL
    assert c._unsub_refresh is not None  # the 3 s poll is scheduled
    fake20.external_change(mv=-11.0)
    await poll(hass, entry)  # the poll shows the change
    assert hass.states.get(VOLUME).state == "-11.0"
    fake20.others_held = 0  # a place is free again
    await until(lambda: fake20.held == 1)
    assert c.waiting and c.update_interval is None


async def test_a_restart_closes_the_connection_and_starts_again(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    """wa 4: the client closes the connection itself (the device sends no close), the device goes away and comes
    back with a new start; the entities go unavailable and come back; waiting starts again from the new state."""
    c = _coordinator(pushed)
    seen: list[str] = []
    async_track_state_change_event(hass, [VOLUME], lambda event: seen.append(event.data["new_state"].state))
    reads = fake20.requests.count("/dsp/state")
    restart = asyncio.create_task(fake20.restart(down=4.0))  # Windows takes ~2 s to refuse a connection
    await until(lambda: fake20.closed_after_end == 1)  # closed by the client, at once
    assert c.wait_ends["restarting"] == 1
    await until(lambda: fake20._runner is None)
    await poll(hass, pushed)  # the poll finds nobody
    assert hass.states.get(VOLUME).state == STATE_UNAVAILABLE
    await restart
    await until(lambda: fake20.held == 1 and c.waiting)  # back by itself, and waited on again
    assert seen[0] == STATE_UNAVAILABLE and seen[-1] == "-34.5"
    assert fake20.requests.count("/dsp/state") > reads  # the state was read again after the device was away
    assert _waits(fake20)[-1] == f"/dsp/wait/{fake20.tag()}" and fake20.tag().startswith(fake20.start_id)


async def test_no_wait_on_a_device_that_offers_it_is_asked_again_later(
    hass: HomeAssistant, fake20: FakePreamp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """404 from a device whose state has "ws" (a preamp that is just starting might answer so for a moment): polled,
    as 0.2.0 does, and asked again after PUSH_NOT_FOUND_RETRY (60 s in use), not never."""
    monkeypatch.setattr(coordinator_module, "PUSH_NOT_FOUND_RETRY", 0.5, raising=False)
    fake20.wait_missing = True
    entry = await _setup(hass, fake20)
    c = _coordinator(entry)
    await until(lambda: c.wait_ends["no_push"] == 1)
    assert not c.waiting and c._unsub_refresh is not None
    fake20.external_change(mv=-10.0)
    await poll(hass, entry)
    assert hass.states.get(VOLUME).state == "-10.0"
    await until(lambda: c.wait_ends["no_push"] >= 2)  # asked again, with no restart of the device in between
    fake20.wait_missing = False
    await until(lambda: fake20.held == 1 and c.waiting)


@pytest.mark.parametrize("code", [503, 500])
async def test_busy_polls_then_waits_again(hass: HomeAssistant, fake20: FakePreamp, code: int) -> None:
    fake20.wait_error = code
    entry = await _setup(hass, fake20)
    c = _coordinator(entry)
    await until(lambda: c.wait_ends["busy"] >= 1)
    assert hass.states.get(VOLUME).state == "-34.5"  # the poll keeps it available
    fake20.wait_error = None
    await until(lambda: fake20.held == 1)
    assert c.waiting


async def test_a_reply_that_is_not_a_wait_s(hass: HomeAssistant, fake20: FakePreamp) -> None:
    fake20.wait_bad_reply = True
    entry = await _setup(hass, fake20)
    c = _coordinator(entry)
    await until(lambda: c.wait_ends["bad_reply"] >= 1)
    assert not c.waiting
    fake20.wait_bad_reply = False
    await until(lambda: fake20.held == 1)


async def test_a_wait_with_no_answer_ends_at_its_own_time_limit(hass: HomeAssistant, fake20: FakePreamp) -> None:
    """The device holds and never answers: the wait ends after ws + PUSH_MARGIN; the poll decides availability."""
    fake20.wait_hangs = True
    entry = await _setup(hass, fake20)
    c = _coordinator(entry)
    await until(lambda: c.wait_ends["lost"] >= 1, limit=4)
    assert hass.states.get(VOLUME).state == "-34.5"  # the device still answers polls
    await until(lambda: fake20.waits_closed_by_client >= 1)  # the client closed the connection it gave up on
    fake20.wait_hangs = False
    await until(lambda: fake20.held == 1 and c.waiting)


async def test_the_connection_ends_with_no_answer(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    """A power cut or a crash: the held wait's connection ends. Unavailable, then back by itself."""
    c = _coordinator(pushed)
    await fake20.go_away()
    await until(lambda: c.wait_ends["lost"] == 1)
    await hass.async_block_till_done()
    await until(lambda: hass.states.get(VOLUME).state == STATE_UNAVAILABLE)
    await fake20.come_back()
    await poll(hass, pushed)
    assert hass.states.get(VOLUME).state == "-34.5"
    await until(lambda: fake20.held == 1 and c.waiting)


# --------------------------------------------------------------------------------- the connection closed
async def test_unload_closes_the_waiting_connection(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    assert await hass.config_entries.async_unload(pushed.entry_id)
    await until(lambda: fake20.held == 0)
    assert fake20.waits_closed_by_client == 1  # the device saw the connection closed, not only the task end
    waits = len(_waits(fake20))
    await asyncio.sleep(0.3)
    assert len(_waits(fake20)) == waits


async def test_reload_closes_the_old_wait_before_the_new_one(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    assert await hass.config_entries.async_reload(pushed.entry_id)
    await hass.async_block_till_done()
    await until(lambda: fake20.held == 1 and fake20.waits_closed_by_client == 1)
    assert fake20.max_held_seen == 1


async def test_home_assistant_stopping_closes_the_waiting_connection(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await until(lambda: fake20.held == 0)
    assert fake20.waits_closed_by_client == 1


# --------------------------------------------------------------------------------- older firmware, diagnostics
async def test_older_firmware_is_polled_as_before(
    hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp
) -> None:
    """20.04 (the `entry` fixture): no "ws" in the state, so no wait is ever asked for."""
    for _ in range(3):
        await tick(hass)
    assert not _waits(fake) and fake.requests.count("/dsp/poll/9") == 4
    assert not _coordinator(entry).waiting


async def test_diagnostics_say_how_the_device_is_followed(
    hass: HomeAssistant, pushed: MockConfigEntry, fake20: FakePreamp
) -> None:
    c = _coordinator(pushed)
    await until(lambda: c.wait_ends["timed_out"] >= 1)
    diag = await async_get_config_entry_diagnostics(hass, pushed)
    push = diag["push"]
    assert push["by"] == "waiting" and push["why_polled"] is None
    assert dt_util.parse_datetime(push["since"]) <= dt_util.utcnow()
    assert push["push_offered"] is True
    assert push["wait_ends"]["timed_out"] >= 1
    assert push["last_unexpected_error"] is None and push["replies_dropped"] == 0
    text = repr(diag)
    assert "0200005E0001" not in text and "0200005e0001" not in text and fake20.host not in text


async def _diagnostics_when(hass: HomeAssistant, entry: MockConfigEntry, why: str) -> dict:
    c = _coordinator(entry)
    await until(lambda: not c.waiting and c.why_polled == why)
    return (await async_get_config_entry_diagnostics(hass, entry))["push"]


async def test_diagnostics_say_why_the_device_is_polled(
    hass: HomeAssistant, fake20: FakePreamp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polled because of no room, then of an error nobody expected: the reason, since when, the error's kind and
    no text of its message (which could carry an address)."""
    fake20.others_held = 2
    entry = await _setup(hass, fake20)
    push = await _diagnostics_when(hass, entry, "no_room")
    assert push["by"] == "polling" and push["wait_ends"]["no_room"] >= 1
    since = push["since"]
    fake20.others_held = 0

    async def wait(self, token: str, limit: float):
        raise RuntimeError(f"made to fail at {fake20.host}")

    monkeypatch.setattr(DspHttpDevice, "wait_for_change", wait)
    push = await _diagnostics_when(hass, entry, "unexpected_error")
    assert push["since"] > since
    assert push["wait_ends"]["unexpected"] >= 1 and push["last_unexpected_error"] == "RuntimeError"
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert "made to fail" not in repr(diag) and fake20.host not in repr(diag)


async def test_diagnostics_when_the_device_has_no_wait(
    hass: HomeAssistant, fake20: FakePreamp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(coordinator_module, "PUSH_NOT_FOUND_RETRY", 30.0, raising=False)
    fake20.wait_missing = True
    entry = await _setup(hass, fake20)
    push = await _diagnostics_when(hass, entry, "not_found")
    assert push["wait_ends"]["no_push"] == 1


async def test_diagnostics_of_older_firmware(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    push = (await async_get_config_entry_diagnostics(hass, entry))["push"]
    assert push["by"] == "polling" and push["why_polled"] == "no_push_offered" and push["push_offered"] is False


async def test_diagnostics_leave_out_the_learned_remote_codes(hass: HomeAssistant) -> None:
    """The codes learned from the owner's remote (``ir.k``): only how many there are."""
    fake = FakePreamp(firmware="20.08")
    fake.state["ir"]["k"] = [{"p": 1, "a": 4, "c": 8}, {"p": 1, "a": 4, "c": 9}]  # made up
    await fake.start()
    try:
        entry = await _setup(hass, fake)
        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert diag["last_state"]["ir"]["k"] == 2
        assert diag["last_state"]["ir"]["sp"] == fake.state["ir"]["sp"]  # the rest of "ir" as it is
        assert diag["last_status"]["k"] == 0  # the status's "k" (the input's lock) is another key
        assert fake.state["ir"]["k"][0] == {"p": 1, "a": 4, "c": 8}  # the coordinator's copy untouched
        assert isinstance(entry.runtime_data.coordinator.data.state.raw["ir"]["k"], list)
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        await fake.stop()
