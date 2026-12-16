"""USB Recording (firmware 20.82 on, docs/interface.md, section 10) against the fake preamp on 21.07: what a computer
records over USB, Off, Recording or Silent, with the firmware's reason while Silent. It exists only where the state
carries src.u.i; it follows the preamp by the USB part's announce rule (nr, one /dsp/np read per raise, no state
read); a value this version does not know is unknown; and a track that plays meanwhile is not disturbed. The
sequences are those the firmware's own cases showed on board 1."""

from __future__ import annotations

import asyncio
import logging

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import ATTR_DEVICE_CLASS, STATE_OFF, STATE_PLAYING, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, State
from homeassistant.helpers.event import async_track_state_change_event
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs.device import StateInfo
from custom_components.starpoint_labs.functions import FUNCTIONS, RESERVED, SENSOR
from custom_components.starpoint_labs.protocols import dsp_http
from tests.fake_preamp import FakePreamp
from tests.test_player import (  # noqa: F401  (short_times: the same short waits as the player's tests)
    PLAYER,
    SOURCE,
    _c,
    _entities,
    _np,
    _settle,
    _setup,
    short_times,
    until,
)
from tests.test_usb_source import USB_RATE

REC = "sensor.dsp_preamp_usb_recording"
ANNOUNCE_S = 0.3  # the firmware's second, shorter
PLAYER_192 = "the network player plays at 192000 Hz"

# Every reason the firmware has, in the order it tests them (two carry a rate: examples of each)
REASONS = (
    "a restart",
    "full speed: 48000 Hz at most",
    "standby",
    "a firmware upload",
    "the clocks start",
    PLAYER_192,
    "bench plays at 96000 Hz",
    "the clocks change to the recording's rate",
)

# The 24 entities of 0.4.2 on 20.37 to 20.81, and the ends of their unique IDs: never to change
ENTITIES_24 = {
    "binary_sensor.dsp_preamp_spdif_locked": "_input_signal",
    "media_player.dsp_preamp_network_player": "_player",
    "number.dsp_preamp_master_volume": "_volume",
    **{f"number.dsp_preamp_output_group_{n}_trim": f"_group_trim_{n}" for n in range(1, 5)},
    "select.dsp_preamp_output_group_mode": "_mode",
    "select.dsp_preamp_preset": "_preset",
    "select.dsp_preamp_source": "_source",
    **{f"sensor.dsp_preamp_output_group_{n}_name": f"_group_name_{n}" for n in range(1, 5)},
    "sensor.dsp_preamp_output_group_mode_name": "_mode_name",
    "sensor.dsp_preamp_spdif_input_sample_rate": "_input_format",
    "sensor.dsp_preamp_usb_input_sample_rate": "_usb_format",
    "switch.dsp_preamp_mute": "_mute",
    **{f"switch.dsp_preamp_output_group_{n}_mute": f"_group_mute_{n}" for n in range(1, 5)},
    "switch.dsp_preamp_shutdown": "_shutdown",
    "switch.dsp_preamp_standby": "_standby",
}


@pytest.fixture
async def fake107():
    """A preamp on firmware 21.07, which holds a wait for 0.3 s at most and announces a change of the USB part at
    most every 0.3 s. As recorded: Network is the source, a computer attached, neither streaming nor recording."""
    f = FakePreamp(firmware="21.07")
    f.hold_s = 0.3
    f.usb_gap_s = ANNOUNCE_S
    await f.start()
    yield f
    await f.stop()


@pytest.fixture
async def pushed107(hass: HomeAssistant, fake107: FakePreamp) -> MockConfigEntry:
    e = await _setup(hass, fake107)
    await until(lambda: fake107.held == 1)
    return e


def _shown(hass: HomeAssistant) -> tuple[str, str | None]:
    st = hass.states.get(REC)
    return st.state, st.attributes.get("reason")


async def _rec(hass: HomeAssistant, fake: FakePreamp, shown: tuple[str, str | None], **keys) -> None:
    """A change of the recording, made once the firmware's second since the last raise is over (so it is raised at
    once), and Home Assistant showing it within a second."""
    await asyncio.sleep(ANNOUNCE_S)
    fake.set_usb(**keys)
    await until(lambda: _shown(hass) == shown, limit=1.0)
    await _settle(hass, fake)


def _ids(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    return {k: v.unique_id.removeprefix(entry.entry_id) for k, v in _entities(hass, entry.entry_id).items()}


# --------------------------------------------------------------------------------- the function and who gets it
def test_the_function() -> None:
    """Defined once, generically: a sensor with three fixed states and a reason; no reserved ID; the dsp-http key is
    the USB part's i, read with the part, the reason beside it."""
    f = FUNCTIONS["usb_recording"]
    assert (f.platform, f.options, f.reason, f.category, f.numbered) == (
        SENSOR,
        ("off", "recording", "silent"),
        "reason",
        None,
        False,
    )
    assert f.id not in RESERVED
    key = dsp_http.DEFAULT_KEYS["usb_recording"]
    assert (key.path, key.values, key.reason, key.part) == ("src.u.i", (0, 1, 2), "src.u.iw", True)


async def test_21_07_adds_usb_recording(hass: HomeAssistant, pushed107: MockConfigEntry) -> None:
    """The state carries src.u.i: 25 entities, the 24 with the same entity IDs and unique IDs. USB Recording, a
    primary sensor (no category, as USB Input Sample Rate), shows Off with no reason; Home Assistant offers its three
    states."""
    ids = _ids(hass, pushed107)
    assert len(ids) == 25
    assert ids.pop(REC) == "_usb_recording"
    assert ids == ENTITIES_24
    st = hass.states.get(REC)
    assert st.state == "off" and "reason" not in st.attributes
    assert st.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENUM
    assert st.attributes["options"] == ["off", "recording", "silent"]
    assert st.attributes["friendly_name"] == "DSP Preamp USB Recording"
    assert _entities(hass, pushed107.entry_id)[REC].entity_category is None


@pytest.mark.parametrize("firmware", ["20.71", "20.81"])
async def test_older_firmware_keeps_its_24(hass: HomeAssistant, firmware: str) -> None:
    """20.37 to 20.81 report the USB part without i: no USB Recording, the 24 as they were."""
    fake = FakePreamp(firmware=firmware)
    fake.hold_s = 0.3
    await fake.start()
    try:
        e = await _setup(hass, fake)
        assert _ids(hass, e) == ENTITIES_24
        assert hass.states.get(REC) is None
        await hass.config_entries.async_unload(e.entry_id)
    finally:
        await fake.stop()


async def test_no_usb_part_no_recording(hass: HomeAssistant, fake107: FakePreamp) -> None:
    """A state with no USB part yet (the USB device starts just after the web server): no USB Recording, as no USB
    Input Sample Rate; decided by the key, not by the firmware's number."""
    fake107.usb_started = False
    e = await _setup(hass, fake107)
    ids = _ids(hass, e)
    assert REC not in ids and USB_RATE not in ids
    await hass.config_entries.async_unload(e.entry_id)


# --------------------------------------------------------------------------------- states and reasons
async def test_off_recording_silent_and_every_reason(hass: HomeAssistant, pushed107: MockConfigEntry, fake107) -> None:
    """Off, Recording, Silent for i 0, 1, 2; while Silent the reason in the firmware's words, each of the eight;
    gone again after it. Each change: one raise of nr, one /dsp/np read, no state read."""
    c = _c(pushed107)
    states, parts, nps, raises = c.state_reads, c.part_reads, _np(fake107), fake107.usb_raises
    steps: list[tuple[dict, tuple[str, str | None]]] = [({"i": 1}, ("recording", None))]
    steps += [({"i": 2, "iw": why}, ("silent", why)) for why in REASONS]
    steps += [({"i": 1}, ("recording", None)), ({"i": 0}, ("off", None))]
    for n, (keys, shown) in enumerate(steps, 1):
        await _rec(hass, fake107, shown, **keys)
        assert fake107.usb_raises == raises + n
        assert (c.part_reads, _np(fake107)) == (parts + n, nps + n), shown  # one /dsp/np per raise
        assert ("reason" in hass.states.get(REC).attributes) == (shown[0] == "silent")
    assert c.state_reads == states  # r never moved: no state read
    assert hass.states.get(USB_RATE).state == "Not streaming"  # a recording is not a stream to the preamp


async def test_an_unknown_value_is_unknown(
    hass: HomeAssistant, pushed107: MockConfigEntry, fake107: FakePreamp, caplog: pytest.LogCaptureFixture
) -> None:
    """A value of i this version does not know (a later firmware's 3) is unknown, never one of the three, with no
    reason, and nothing in the log; the next known value is shown again."""
    await _rec(hass, fake107, ("recording", None), i=1)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="custom_components.starpoint_labs"):
        await _rec(hass, fake107, (STATE_UNKNOWN, None), i=3)
        assert _c(pushed107).last_update_success
        await _rec(hass, fake107, ("silent", "standby"), i=2, iw="standby")
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_an_unknown_value_with_a_reason_shows_no_reason() -> None:
    """The protocol keeps what came (the reason too); the entity shows neither for a state it does not know."""
    device = dsp_http.DspHttp().connect("192.0.2.10", 80, None)  # type: ignore[arg-type]
    raw = {"nr": 5, "src": {"s": 1, "u": {"c": 1, "s": 0, "r": 48000, "p": 0, "n": "Not streaming", "i": 3, "iw": "x"}}}
    reading = device._reading(raw, status=False, part=True)
    assert reading.values["usb_recording"] == StateInfo(None, "x")
    raw["src"]["u"]["i"] = 2
    assert device._reading(raw, status=False, part=True).values["usb_recording"] == StateInfo(2, "x")
    del raw["src"]["u"]["i"]
    assert "usb_recording" not in device._reading(raw, status=False, part=True).values


# --------------------------------------------------------------------------------- the firmware's cases
async def test_a_recording_alone(hass: HomeAssistant, pushed107: MockConfigEntry, fake107: FakePreamp) -> None:
    """Nothing played: the recording starts (i 1), the computer sets its rate (u.r moves, u.s stays 0: two raises,
    two reads), and stops. USB Input Sample Rate stays "Not streaming" all along."""
    c = _c(pushed107)
    parts, raises = c.part_reads, fake107.usb_raises
    await _rec(hass, fake107, ("recording", None), i=1)
    await asyncio.sleep(ANNOUNCE_S)
    fake107.set_usb(r=48000)
    await until(lambda: c.part_reads == parts + 2)
    await _settle(hass, fake107)
    assert _shown(hass) == ("recording", None)
    await _rec(hass, fake107, ("off", None), i=0)
    assert fake107.usb_raises - raises == 3 and c.part_reads - parts == 3
    assert hass.states.get(USB_RATE).state == "Not streaming"


async def test_another_rate_while_the_player_plays(hass: HomeAssistant, fake107: FakePreamp) -> None:
    """A 48 kHz recording while the player plays at 192 kHz: Silent, the player's rate in the reason. The player
    stops: within 0.1 s the clocks change, start, and the recording carries the output: Recording, shown within about
    a second, the steps between costing no more than one raise per firmware's second, one read per raise."""
    fake107.play_track(1, e=30.0)
    e = await _setup(hass, fake107)
    await until(lambda: fake107.held == 1)
    c = _c(e)
    await _rec(hass, fake107, ("silent", PLAYER_192), i=2, iw=PLAYER_192, r=48000)
    assert hass.states.get(PLAYER).state == STATE_PLAYING
    await asyncio.sleep(ANNOUNCE_S)
    parts, raises = c.part_reads, fake107.usb_raises
    fake107.set_player(st="Idle")  # the player stops: nr raised for it
    for keys in ({"iw": "the clocks change to the recording's rate"}, {"iw": "the clocks start"}, {"i": 1}):
        fake107.set_usb(**keys)
        await asyncio.sleep(0.03)
    await until(lambda: _shown(hass) == ("recording", None), limit=ANNOUNCE_S + 1.0)
    await asyncio.sleep(ANNOUNCE_S + 0.1)
    await _settle(hass, fake107)
    usb_raised = fake107.usb_raises - raises
    assert 1 <= usb_raised <= 2  # the first change at once, the rest when the second is over
    assert c.part_reads - parts <= usb_raised + 1  # and the player's raise
    assert _shown(hass) == ("recording", None)
    assert hass.states.get(PLAYER).state == "idle"
    await hass.config_entries.async_unload(e.entry_id)


async def test_a_detach_during_a_recording(hass: HomeAssistant, pushed107: MockConfigEntry, fake107) -> None:
    """The computer leaves while recording: Off, "No computer"; it comes back: Off, "Not streaming"."""
    await _rec(hass, fake107, ("recording", None), i=1)
    await _rec(hass, fake107, ("off", None), c=0)
    assert hass.states.get(USB_RATE).state == "No computer"
    await asyncio.sleep(ANNOUNCE_S)
    fake107.set_usb(c=1, i=0)
    await until(lambda: hass.states.get(USB_RATE).state == "Not streaming", limit=1.0)
    assert _shown(hass) == ("off", None)


async def test_standby_and_the_wake(hass: HomeAssistant, pushed107: MockConfigEntry, fake107: FakePreamp) -> None:
    """Standby from the front panel during a recording: Silent, "standby"; at the wake, Recording again."""
    await _rec(hass, fake107, ("recording", None), i=1)
    await asyncio.sleep(ANNOUNCE_S)
    fake107._power("standby", 1)
    await until(lambda: _shown(hass) == ("silent", "standby"), limit=1.0)
    await _settle(hass, fake107)
    assert hass.states.get(PLAYER).state == STATE_OFF
    await asyncio.sleep(ANNOUNCE_S)
    fake107._power("standby", 0)
    await until(lambda: _shown(hass) == ("recording", None), limit=1.0)


async def test_an_upload(hass: HomeAssistant, pushed107: MockConfigEntry, fake107: FakePreamp) -> None:
    """An upload during a recording: Silent, "a firmware upload", until the preamp restarts; after the restart the
    computer no longer records: Off."""
    await _rec(hass, fake107, ("recording", None), i=1)
    await _rec(hass, fake107, ("silent", "a firmware upload"), i=2, iw="a firmware upload")
    fake107.state["src"]["u"].update(i=0, iw=None)  # what the preamp reports when it is back
    await fake107.restart()
    await until(lambda: _shown(hass) == ("off", None), limit=5.0)


# --------------------------------------------------------------------------------- a track playing meanwhile
async def test_a_recording_leaves_the_track_as_it_plays(hass: HomeAssistant, fake107: FakePreamp) -> None:
    """The network player plays a track; a recording starts, falls silent, carries the output again and stops. nr
    moves with each change and the part is read each time, but the media player stays playing with the same title,
    and its position is not taken again: no jump back, the time it was read unchanged."""
    fake107.play_track(1, e=30.0)
    e = await _setup(hass, fake107)
    await until(lambda: fake107.held == 1)
    first = hass.states.get(PLAYER)
    assert first.state == STATE_PLAYING and first.attributes["media_title"] == "Sweet Sixteen"
    at = first.attributes["media_position_updated_at"]
    seen: list[State] = []

    def changed(event: Event) -> None:
        seen.append(event.data["new_state"])

    unsub = async_track_state_change_event(hass, [PLAYER], changed)
    parts = _c(e).part_reads
    for keys, shown in (
        ({"i": 1, "r": 44100}, ("recording", None)),
        ({"i": 2, "iw": "the clocks start"}, ("silent", "the clocks start")),
        ({"i": 1}, ("recording", None)),
        ({"i": 0}, ("off", None)),
    ):
        await _rec(hass, fake107, shown, **keys)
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
