"""Changes of the USB part arriving (firmware 20.76 on, docs/interface.md, section 10) against the fake preamp on
20.81: a change raises nr, one a second at most, and the integration reads /dsp/np once for it, as for any change of
the player. The USB rate line and the source follow within the wait's turn-around; a run of quick changes costs no
more than about one read a second; and a track that plays meanwhile keeps its state, title and position."""

from __future__ import annotations

import asyncio
import time

import pytest
from homeassistant.const import STATE_PLAYING
from homeassistant.core import Event, HomeAssistant, State
from homeassistant.helpers.event import async_track_state_change_event
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fake_preamp import FakePreamp
from tests.test_player import (  # noqa: F401  (short_times: the same short waits as the player's tests)
    PLAYER,
    SOURCE,
    _c,
    _np,
    _settle,
    _setup,
    short_times,
    until,
)
from tests.test_usb_source import USB_RATE

ANNOUNCE_S = 0.3  # the firmware's second, shorter


@pytest.fixture
async def fake81():
    """A preamp on firmware 20.81, which holds a wait for 0.3 s at most and announces a change of the USB part at
    most every 0.3 s. As recorded: USB is the source, a computer streams at 192 kHz."""
    f = FakePreamp(firmware="20.81")
    f.hold_s = 0.3
    f.usb_gap_s = ANNOUNCE_S
    await f.start()
    yield f
    await f.stop()


@pytest.fixture
async def pushed81(hass: HomeAssistant, fake81: FakePreamp) -> MockConfigEntry:
    e = await _setup(hass, fake81)
    await until(lambda: fake81.held == 1)
    return e


async def _usb(hass: HomeAssistant, fake: FakePreamp, shown: str, **keys) -> float:
    """A change of the USB part, made once the firmware's second since the last raise is over (so it is raised at
    once): how long until the rate line shows it."""
    await asyncio.sleep(ANNOUNCE_S)
    start = time.monotonic()
    fake.set_usb(**keys)
    await until(lambda: hass.states.get(USB_RATE).state == shown, limit=2.0)
    took = time.monotonic() - start
    await _settle(hass, fake)
    return took


async def test_usb_changes_arrive(hass: HomeAssistant, pushed81: MockConfigEntry, fake81: FakePreamp) -> None:
    """A stream stopping, a computer leaving and attaching, a stream starting, a new rate: each shown within the
    wait's turn-around (the fake answers a held wait within 5 ms of the change), with one /dsp/np read per raise
    and no state read. The source stays USB throughout."""
    c = _c(pushed81)
    assert hass.states.get(USB_RATE).state == "192 kHz · 24-bit"
    states, parts, nps, raises = c.state_reads, c.part_reads, _np(fake81), fake81.usb_raises
    steps = [
        ("Not streaming", {"s": 0}),
        ("No computer", {"c": 0}),
        ("Not streaming", {"c": 1}),
        ("48 kHz · 24-bit", {"s": 1, "r": 48000}),
        ("96 kHz · 24-bit", {"r": 96000}),
    ]
    for n, (shown, keys) in enumerate(steps, 1):
        took = await _usb(hass, fake81, shown, **keys)
        assert took < 1.0, f"{shown}: {took:.2f} s"
        assert fake81.usb_raises == raises + n
        assert (c.part_reads, _np(fake81)) == (parts + n, nps + n)  # one /dsp/np per raise
        assert hass.states.get(SOURCE).state == "USB"
    assert c.state_reads == states  # r never moved: no state read


async def test_the_usb_device_starting_offers_usb(hass: HomeAssistant, fake81: FakePreamp) -> None:
    """A state with no USB part yet (the USB device starts just after the web server): S/PDIF and Network. The USB
    device starting raises nr, and the source offers USB from the /dsp/np read that follows, with no state read."""
    fake81.usb_started = False
    e = await _setup(hass, fake81)
    await until(lambda: fake81.held == 1)
    assert hass.states.get(SOURCE).attributes["options"] == ["S/PDIF", "Network"]
    states = _c(e).state_reads
    await asyncio.sleep(ANNOUNCE_S)
    fake81.usb_started = True
    await until(lambda: hass.states.get(SOURCE).attributes["options"] == ["S/PDIF", "Network", "USB"], limit=2.0)
    assert hass.states.get(SOURCE).state == "USB"
    assert _c(e).state_reads == states
    await hass.config_entries.async_unload(e.entry_id)


async def test_quick_changes_cost_about_one_read_a_second(
    hass: HomeAssistant, pushed81: MockConfigEntry, fake81: FakePreamp
) -> None:
    """A computer's stream starting and stopping every 20 ms for 1.5 s: the firmware raises nr once per its second
    at most, and the integration reads /dsp/np at most once per raise. The last state is shown."""
    c = _c(pushed81)
    await asyncio.sleep(ANNOUNCE_S)
    parts, raises = c.part_reads, fake81.usb_raises
    loop = asyncio.get_running_loop()
    start = loop.time()
    n = 0
    while loop.time() - start < 1.5:
        n += 1
        fake81.set_usb(s=n % 2, r=(44100, 48000, 96000)[n % 3])
        await asyncio.sleep(0.02)
    fake81.set_usb(s=1, r=88200)
    elapsed = loop.time() - start
    await until(lambda: hass.states.get(USB_RATE).state == "88.2 kHz · 24-bit", limit=2.0)
    await asyncio.sleep(ANNOUNCE_S + 0.1)
    await _settle(hass, fake81)
    raised = fake81.usb_raises - raises
    assert n > 20  # (Windows sleeps in steps of about 15 ms)
    assert 1 <= raised <= elapsed / ANNOUNCE_S + 2  # one a second (here 0.3 s) at most
    assert c.part_reads - parts <= raised  # one read per raise at most
    assert hass.states.get(USB_RATE).state == "88.2 kHz · 24-bit"


async def test_a_usb_change_leaves_the_track_as_it_plays(hass: HomeAssistant, fake81: FakePreamp) -> None:
    """The network player plays a track; a computer starts and stops streams to USB meanwhile. nr moves with each
    change and the part is read each time, but the media player stays playing (never buffering or idle on the
    way), with the same title, and its position is not taken again: no jump back, the time it was read unchanged."""
    fake81.state["src"]["s"] = 1  # Network
    fake81.set_usb(s=0)
    fake81.play_track(1, e=30.0)
    e = await _setup(hass, fake81)
    await until(lambda: fake81.held == 1)
    first = hass.states.get(PLAYER)
    assert first.state == STATE_PLAYING and first.attributes["media_title"] == "Sweet Sixteen"
    at = first.attributes["media_position_updated_at"]
    seen: list[State] = []

    def changed(event: Event) -> None:
        seen.append(event.data["new_state"])

    unsub = async_track_state_change_event(hass, [PLAYER], changed)
    parts = _c(e).part_reads
    for shown, keys in (
        ("48 kHz · 24-bit", {"s": 1, "r": 48000}),
        ("96 kHz · 24-bit", {"r": 96000}),
        ("Not streaming", {"s": 0}),
        ("No computer", {"c": 0}),
    ):
        await _usb(hass, fake81, shown, **keys)
    unsub()
    assert _c(e).part_reads == parts + 4  # the part was read for each change
    now = hass.states.get(PLAYER)
    for st in [*seen, now]:
        assert st.state == STATE_PLAYING
        assert st.attributes["media_title"] == "Sweet Sixteen"
        assert st.attributes["media_position_updated_at"] == at  # the position as first taken, counted on
    assert now.attributes["media_position"] == first.attributes["media_position"]
    assert hass.states.get(SOURCE).state == "Network"
    await hass.config_entries.async_unload(e.entry_id)
