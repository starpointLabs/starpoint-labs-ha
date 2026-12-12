"""USB as the source's third option (firmware 20.37 on, docs/interface.md, section 10) against the fake preamp: only
where the state reports the USB part, chosen from the select and the media player, refused as the firmware refuses,
a USB the device reports but does not offer, and the USB rate line shown as S/PDIF's is."""

from __future__ import annotations

import logging

import pytest
from homeassistant.components.media_player import ATTR_INPUT_SOURCE
from homeassistant.const import ATTR_ENTITY_ID, ATTR_OPTION
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fake_preamp import FakePreamp
from tests.test_player import (  # noqa: F401  (short_times: the same short waits as the player's tests)
    PLAYER,
    SOURCE,
    _c,
    _call,
    _entities,
    _sets,
    _settle,
    _setup,
    short_times,
    until,
)

USB_RATE = "sensor.dsp_preamp_usb_input_sample_rate"
SPDIF_RATE = "sensor.dsp_preamp_spdif_input_sample_rate"


@pytest.fixture
async def fake71():
    """A preamp on firmware 20.71 (USB, plain play and pause), which holds a wait for 0.3 s at most. As recorded:
    USB is the source, a computer attached, nothing streaming."""
    f = FakePreamp(firmware="20.71")
    f.hold_s = 0.3
    await f.start()
    yield f
    await f.stop()


@pytest.fixture
async def pushed71(hass: HomeAssistant, fake71: FakePreamp) -> MockConfigEntry:
    e = await _setup(hass, fake71)
    await until(lambda: fake71.held == 1)
    return e


async def _select(hass: HomeAssistant, option: str) -> None:
    await hass.services.async_call(
        "select", "select_option", {ATTR_ENTITY_ID: SOURCE, ATTR_OPTION: option}, blocking=True
    )


async def test_20_71_offers_usb(hass: HomeAssistant, pushed71: MockConfigEntry) -> None:
    """The state reports src.u: the source has three options, the media player three sources, USB's rate line a
    sensor beside S/PDIF's. The 23 entities of 0.4.0 are there as they were."""
    ents = _entities(hass, pushed71.entry_id)
    assert len(ents) == 24
    entry_id = pushed71.entry_id
    assert ents[USB_RATE].unique_id == f"{entry_id}_usb_format"
    assert ents[SOURCE].unique_id == f"{entry_id}_source" and ents[PLAYER].unique_id == f"{entry_id}_player"
    src = hass.states.get(SOURCE)
    assert src.state == "USB" and src.attributes["options"] == ["S/PDIF", "Network", "USB"]
    player = hass.states.get(PLAYER)
    assert player.attributes["source"] == "USB"
    assert player.attributes["source_list"] == ["S/PDIF", "Network", "USB"]
    usb = hass.states.get(USB_RATE)
    assert usb.state == "Not streaming" and usb.attributes["friendly_name"] == "DSP Preamp USB Input Sample Rate"
    assert hass.states.get(SPDIF_RATE).state == "No signal"


async def test_20_27_keeps_two_sources(hass: HomeAssistant) -> None:
    """No USB part: S/PDIF and Network, no USB rate line; the 23 entities of 0.4.0."""
    fake = FakePreamp(firmware="20.27")
    fake.hold_s = 0.3
    await fake.start()
    try:
        e = await _setup(hass, fake)
        assert len(_entities(hass, e.entry_id)) == 23
        assert hass.states.get(SOURCE).attributes["options"] == ["S/PDIF", "Network"]
        assert hass.states.get(PLAYER).attributes["source_list"] == ["S/PDIF", "Network"]
        assert hass.states.get(USB_RATE) is None
        with pytest.raises(HomeAssistantError):  # not an option of this device: Home Assistant refuses it itself
            await _select(hass, "USB")
        assert not [s for s in _sets(fake) if "src:3" in s]
        await hass.config_entries.async_unload(e.entry_id)
    finally:
        await fake.stop()


async def test_choosing_usb(hass: HomeAssistant, pushed71: MockConfigEntry, fake71: FakePreamp) -> None:
    await _select(hass, "S/PDIF")
    assert hass.states.get(SOURCE).state == "S/PDIF" and fake71.state["src"]["s"] == 0
    await _select(hass, "USB")
    assert _sets(fake71)[-1] == "/dsp/set/src:3"
    assert hass.states.get(SOURCE).state == "USB" and hass.states.get(PLAYER).attributes["source"] == "USB"
    await _call(hass, "select_source", **{ATTR_INPUT_SOURCE: "Network"})
    assert _sets(fake71)[-1] == "/dsp/set/src:1"
    await _call(hass, "select_source", **{ATTR_INPUT_SOURCE: "USB"})
    assert _sets(fake71)[-1] == "/dsp/set/src:3"
    assert hass.states.get(SOURCE).state == "USB"


async def test_usb_with_no_computer_and_in_standby(
    hass: HomeAssistant, pushed71: MockConfigEntry, fake71: FakePreamp
) -> None:
    """As on the front panel: chosen with no computer attached, and in standby."""
    await _select(hass, "Network")
    fake71.set_usb(c=0)
    fake71.external_change(sb=1)
    await _settle(hass, fake71)
    await _select(hass, "USB")
    assert hass.states.get(SOURCE).state == "USB"
    assert hass.states.get(USB_RATE).state == "No computer"  # read with the command's state


async def test_usb_refused_when_shut_down(hass: HomeAssistant, pushed71: MockConfigEntry, fake71: FakePreamp) -> None:
    await _select(hass, "Network")
    fake71.external_change(sd=1, sb=1, rs=1)
    await _settle(hass, fake71)
    with pytest.raises(HomeAssistantError) as err:
        await _select(hass, "USB")
    assert err.value.translation_key == "shut_down"
    assert hass.states.get(SOURCE).state == "Network"


async def test_usb_refused_without_the_licence(
    hass: HomeAssistant, pushed71: MockConfigEntry, fake71: FakePreamp
) -> None:
    """The firmware's own reason (400 "bad") in Home Assistant's error, and nothing changes."""
    await _select(hass, "Network")
    fake71.refuse_all_sets = True
    with pytest.raises(HomeAssistantError) as err:
        await _select(hass, "USB")
    assert err.value.translation_key == "refused" and err.value.translation_placeholders["reason"] == "bad"
    assert hass.states.get(SOURCE).state == "Network"


async def test_usb_reported_but_not_offered(
    hass: HomeAssistant, fake71: FakePreamp, caplog: pytest.LogCaptureFixture
) -> None:
    """A state that says 3 with no USB part (a firmware whose USB device has not started): unknown, as 0.4.0
    showed it, and one log line however often it is read."""
    fake71.usb_started = False
    caplog.set_level(logging.WARNING)
    e = await _setup(hass, fake71)
    await until(lambda: fake71.held == 1)
    assert hass.states.get(SOURCE).state == "unknown"
    assert hass.states.get(SOURCE).attributes["options"] == ["S/PDIF", "Network"]
    assert hass.states.get(PLAYER).attributes.get("source") is None
    assert hass.states.get(PLAYER).attributes["source_list"] == ["S/PDIF", "Network"]
    assert hass.states.get(USB_RATE) is None  # no USB part at set-up: no USB rate line
    for v in (-20.0, -21.0):  # more state reads, still 3 and no USB part
        fake71.external_change(mv=v)
        await _settle(hass, fake71)
    assert _c(e).state_reads >= 3
    lines = [r for r in caplog.records if "does not offer" in r.getMessage()]
    assert len(lines) == 1 and "'USB'" in lines[0].getMessage() and SOURCE in lines[0].getMessage()
    # The USB device starts: USB is offered from the next state read, without a reload
    fake71.usb_started = True
    fake71.external_change(mv=-22.0)
    await _settle(hass, fake71)
    assert hass.states.get(SOURCE).state == "USB"
    assert hass.states.get(SOURCE).attributes["options"] == ["S/PDIF", "Network", "USB"]
    await hass.config_entries.async_unload(e.entry_id)


async def test_the_usb_rate_line_is_read_with_the_state_and_the_part(
    hass: HomeAssistant, pushed71: MockConfigEntry, fake71: FakePreamp
) -> None:
    """A change of the USB part moves neither r nor nr: nothing is read for it, and the rate line shows what the
    last state or part read held. No timer reads it."""
    c = _c(pushed71)
    states, parts = c.state_reads, c.part_reads
    fake71.set_usb(s=1, r=96000)
    answers = len(fake71.wait_answers)
    await until(lambda: fake71.wait_answers[answers:].count(2) >= 3)  # three holds ended: nothing changed
    assert (c.state_reads, c.part_reads) == (states, parts)
    assert hass.states.get(USB_RATE).state == "Not streaming"  # as last read
    fake71.set_player(st="Idle")  # anything that moves nr: the part is read, and the USB part with it
    await _settle(hass, fake71)
    assert c.part_reads == parts + 1
    assert hass.states.get(USB_RATE).state == "96 kHz · 24-bit"
    fake71.set_usb(s=0)
    fake71.external_change(mv=-25.0)  # anything that moves r: the state is read
    await _settle(hass, fake71)
    assert hass.states.get(USB_RATE).state == "Not streaming"
