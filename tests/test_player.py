"""The source and the network player (firmware 20.17 on, docs/interface.md, section 10) against the fake preamp:
which device gets them, what the media player shows in each state, play that never pauses and pause that never
plays, every command and its refusal, how seldom the player's part is read, the second model, diagnostics."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from homeassistant.components.media_player import ATTR_INPUT_SOURCE, ATTR_MEDIA_SEEK_POSITION
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_HOST,
    CONF_PORT,
    STATE_IDLE,
    STATE_OFF,
    STATE_PAUSED,
    STATE_PLAYING,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs import coordinator as coordinator_module
from custom_components.starpoint_labs import models
from custom_components.starpoint_labs.const import CONF_MODEL, CONF_PROTOCOL, DOMAIN
from custom_components.starpoint_labs.coordinator import DeviceData, StarpointCoordinator
from custom_components.starpoint_labs.diagnostics import async_get_config_entry_diagnostics
from tests.conftest import tick
from tests.fake_preamp import FakePreamp
from tests.second_model import MODEL_NAME, TEST_SPEAKER, FakeSpeaker

PLAYER = "media_player.dsp_preamp_network_player"
SOURCE = "select.dsp_preamp_source"
NP = "/dsp/np"


@pytest.fixture(autouse=True)
def short_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordinator_module, "PUSH_MARGIN", 0.5)
    monkeypatch.setattr(coordinator_module, "PUSH_RETRY", 0.3)


async def until(what: Callable[[], bool], limit: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + limit
    while not what():
        assert loop.time() < end, "did not happen in time"
        await asyncio.sleep(0.01)


@pytest.fixture
async def fake27():
    """A preamp on firmware 20.27 (the network player), which holds a wait for 0.3 s at most."""
    f = FakePreamp(firmware="20.27")
    f.hold_s = 0.3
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
async def pushed(hass: HomeAssistant, fake27: FakePreamp) -> MockConfigEntry:
    e = await _setup(hass, fake27)
    await until(lambda: fake27.held == 1)
    return e


def _c(entry: MockConfigEntry) -> StarpointCoordinator:
    return entry.runtime_data.coordinator


def _entities(hass: HomeAssistant, entry_id: str) -> dict[str, er.RegistryEntry]:
    return {e.entity_id: e for e in er.async_entries_for_config_entry(er.async_get(hass), entry_id)}


def _np(fake: FakePreamp) -> int:
    return fake.requests.count(NP)


def _sets(fake: FakePreamp) -> list[str]:
    return [r for r in fake.requests if r.startswith("/dsp/set/")]


async def _call(hass: HomeAssistant, service: str, **data) -> None:
    await hass.services.async_call("media_player", service, {ATTR_ENTITY_ID: PLAYER, **data}, blocking=True)


async def _settle(hass: HomeAssistant, fake: FakePreamp) -> None:
    """The wait answered for the last change has been taken in and the next one is held."""
    await asyncio.sleep(0.05)
    await until(lambda: fake.held == 1)
    await hass.async_block_till_done()


# --------------------------------------------------------------------------------- which device gets them
@pytest.mark.parametrize("firmware", ["20.04", "20.08"])
async def test_older_firmware_keeps_its_21(hass: HomeAssistant, firmware: str) -> None:
    """20.04 to 20.16 report src.s, but have no player behind it: no source, no media player, as before."""
    fake = FakePreamp(firmware=firmware)
    fake.hold_s = 0.3
    await fake.start()
    try:
        entry = await _setup(hass, fake)
        entities = _entities(hass, entry.entry_id)
        assert len(entities) == 21
        assert not [e for e in entities if e.startswith(("media_player.", "select.dsp_preamp_source"))]
        await asyncio.sleep(0.5)
        assert _np(fake) == 0
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        await fake.stop()


async def test_20_27_adds_the_source_and_the_player(hass: HomeAssistant, pushed: MockConfigEntry) -> None:
    entities = _entities(hass, pushed.entry_id)
    assert len(entities) == 23
    assert entities[SOURCE].unique_id == f"{pushed.entry_id}_source"
    assert entities[PLAYER].unique_id == f"{pushed.entry_id}_player"
    # The 21 keep their entity IDs (test_entities.py has them all, from 20.04)
    assert "number.dsp_preamp_master_volume" in entities and "switch.dsp_preamp_standby" in entities
    source = hass.states.get(SOURCE)
    assert (source.name, source.state, source.attributes["options"]) == (
        "DSP Preamp Source",
        "Network",
        ["S/PDIF", "Network"],
    )
    player = hass.states.get(PLAYER)
    assert (player.name, player.state) == ("DSP Preamp Network Player", STATE_IDLE)  # recorded: Lyrion idle
    icons = json.loads((Path(__file__).parents[1] / "custom_components/starpoint_labs/icons.json").read_text("utf-8"))
    assert icons["entity"]["select"]["source"]["default"] == "mdi:import"
    assert icons["entity"]["media_player"]["network_player"]["default"] == "mdi:music"
    assert player.attributes["source_list"] == ["S/PDIF", "Network"] and player.attributes["source"] == "Network"
    assert player.attributes["controller"] == "lyrion"
    # No volume, no mute, no on and off; seek with a track of known length
    features = player.attributes["supported_features"]
    assert features == 4096 | 16384 | 1 | 32 | 16 | 2 | 2048  # stop, play, pause, next, previous, seek, source
    for name in ("volume_level", "is_volume_muted"):
        assert name not in player.attributes


# --------------------------------------------------------------------------------- what it shows
async def test_playing_shows_the_track(hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp) -> None:
    before = dt_util.utcnow()
    fake27.play_track(1, e=30.0)
    await until(lambda: hass.states.get(PLAYER).state == STATE_PLAYING)
    st = hass.states.get(PLAYER)
    a = st.attributes
    assert (a["media_title"], a["media_artist"], a["media_album_name"]) == (
        "Sweet Sixteen",
        "B.B. King",
        "Live At The Apollo",
    )
    assert a["media_duration"] == 645 and 30 <= a["media_position"] <= 31
    assert a["media_position_updated_at"] >= before
    assert a["media_content_type"] == "music"
    # The cover is fetched by Home Assistant itself: the entity shows its own proxy, never the server's address
    assert a["entity_picture"].startswith(f"/api/media_player_proxy/{PLAYER}?token=")
    assert "192.0.2.145" not in repr(st.attributes)


async def test_the_position_is_taken_only_when_it_jumps(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp
) -> None:
    fake27.play_track(0, e=10.0)
    await until(lambda: hass.states.get(PLAYER).state == STATE_PLAYING)
    first = hass.states.get(PLAYER).attributes["media_position_updated_at"]
    await asyncio.sleep(0.3)
    # Another change makes the state be read: its position goes on as counted, so it is not taken again
    fake27.external_change(mv=-20.0)
    await until(lambda: hass.states.get("number.dsp_preamp_master_volume").state == "-20.0")
    assert hass.states.get(PLAYER).attributes["media_position_updated_at"] == first
    # A seek in the Lyrion app: taken
    fake27.set_player(e=200.0)
    await until(lambda: hass.states.get(PLAYER).attributes["media_position"] == 200)
    assert hass.states.get(PLAYER).attributes["media_position_updated_at"] > first


@pytest.mark.parametrize(
    ("st", "shown"),
    [
        ("Playing", STATE_PLAYING),
        ("Paused", STATE_PAUSED),
        ("Buffering", "buffering"),
        ("Idle", STATE_IDLE),
        ("Searching", STATE_IDLE),
        ("Off", STATE_IDLE),
    ],
)
async def test_each_player_state(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp, st: str, shown: str
) -> None:
    fake27.set_player(st="Playing" if st != "Playing" else "Paused")
    await _settle(hass, fake27)
    fake27.set_player(st=st)
    await until(lambda: hass.states.get(PLAYER).state == shown)


async def test_standby_and_shut_down_are_off(hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp) -> None:
    fake27.play_track(0)
    await until(lambda: hass.states.get(PLAYER).state == STATE_PLAYING)
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: "switch.dsp_preamp_standby"}, blocking=True
    )
    await until(lambda: hass.states.get(PLAYER).state == STATE_OFF)
    assert "media_title" not in hass.states.get(PLAYER).attributes  # Home Assistant shows nothing playing when off
    await hass.services.async_call(
        "switch", "turn_off", {ATTR_ENTITY_ID: "switch.dsp_preamp_standby"}, blocking=True
    )
    await until(lambda: hass.states.get(PLAYER).state == STATE_PLAYING)
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: "switch.dsp_preamp_shutdown"}, blocking=True
    )
    await until(lambda: hass.states.get(PLAYER).state == STATE_OFF)
    assert hass.states.get(SOURCE).state == "Network"  # still read


async def test_the_player_stopping_makes_both_unavailable(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp
) -> None:
    fake27.player_started = False
    fake27.state["nr"] += 1  # the player's part changed
    await until(lambda: hass.states.get(PLAYER).state == STATE_UNAVAILABLE)
    assert hass.states.get(SOURCE).state == "unknown"  # the part's reply has no source either
    fake27.player_started = True
    fake27.set_player(st="Idle")
    await until(lambda: hass.states.get(PLAYER).state == STATE_IDLE)
    assert hass.states.get(SOURCE).state == "Network"


# --------------------------------------------------------------------------------- play never pauses
STATES = ("Playing", "Paused", "Buffering", "Idle", "Searching")


@pytest.mark.parametrize("st", STATES)
@pytest.mark.parametrize("who", ["lms", "dlna", "radio"])
async def test_play_never_pauses_and_pause_never_plays(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp, st: str, who: str
) -> None:
    fake27.set_player(c=who, st=st)
    await _settle(hass, fake27)
    await _call(hass, "media_play")
    played = _sets(fake27)
    if st == "Paused" or (st == "Idle" and who != "radio"):
        assert played == ["/dsp/set/np:1"]
        assert fake27.player["st"] == "Playing"
    else:
        assert played == []  # already playing, or play would pause (or wait for a station and pause it)
    await _settle(hass, fake27)
    st_now = fake27.player["st"]
    await _call(hass, "media_pause")
    paused = _sets(fake27)[len(played) :]
    if st_now in ("Playing", "Buffering"):
        assert paused == ["/dsp/set/np:1"] and fake27.player["st"] == "Paused"
    else:
        assert paused == []
    assert "kept" not in fake27.transport  # the radio was never left a toggle for its next station


async def test_a_stale_player_is_read_before_play(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp
) -> None:
    """The last status shows a newer player than the one held: read first, so play never pauses."""
    fake27.set_player(st="Paused")
    await _settle(hass, fake27)
    c = _c(pushed)
    await c.async_stop_push()  # the device's change below is not waited on
    c.waiting = True  # but the integration still takes its data as current
    fake27.set_player(st="Playing")  # in the Lyrion app
    status = await c.device.read_status()  # a status that came in with the newer nr
    c.async_set_updated_data(DeviceData.of(c.data.state, status, c.data.part))
    assert hass.states.get(PLAYER).state == STATE_PAUSED
    reads = _np(fake27)
    await _call(hass, "media_play")
    assert _np(fake27) == reads + 1 and _sets(fake27) == []
    assert hass.states.get(PLAYER).state == STATE_PLAYING


async def test_polled_reads_the_status_before_play(hass: HomeAssistant, fake27: FakePreamp) -> None:
    """Without push the status may be seconds old: it is read again before play or pause is decided."""
    fake27.push = False
    fake27.play_track(0)
    entry = await _setup(hass, fake27)
    assert not _c(entry).waiting
    fake27.set_player(st="Paused")  # nobody has seen it yet
    await _call(hass, "media_pause")
    assert _sets(fake27) == []  # it is paused already: nothing sent (a toggle would have played)
    assert hass.states.get(PLAYER).state == STATE_PAUSED


# --------------------------------------------------------------------------------- the other commands
@pytest.mark.parametrize(
    ("service", "data", "sent"),
    [
        ("media_stop", {}, "np:5"),
        ("media_next_track", {}, "np:2"),
        ("media_previous_track", {}, "np:3"),
        ("media_seek", {ATTR_MEDIA_SEEK_POSITION: 120.5}, "seek:120.5"),
    ],
)
async def test_transport(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp, service: str, data: dict, sent: str
) -> None:
    fake27.play_track(0, e=40.0)
    await _settle(hass, fake27)
    await _call(hass, service, **data)
    assert _sets(fake27) == [f"/dsp/set/{sent}"]
    st = hass.states.get(PLAYER)
    if service == "media_stop":
        assert st.state == STATE_IDLE
    elif service == "media_next_track":
        assert st.attributes["media_title"] == "Sweet Sixteen"
    elif service == "media_previous_track":
        assert st.attributes["media_title"] == "The Thrill Is Gone"
    else:
        assert st.attributes["media_position"] == 120


async def test_the_radio(hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp) -> None:
    """Next and previous step stations; no seek on a live stream; no cover."""
    fake27.set_player(c="radio", st="Playing", ri=0, t="Station One", ar="", al="", d=0.0, cv="", au="")
    await until(lambda: hass.states.get(PLAYER).attributes.get("media_title") == "Station One")
    a = hass.states.get(PLAYER).attributes
    assert not a["supported_features"] & 2  # no seek
    assert "entity_picture" not in a and "media_duration" not in a and a["controller"] == "radio"
    await _call(hass, "media_next_track")
    assert hass.states.get(PLAYER).attributes["media_title"] == "Station Two"


async def test_the_source_both_ways(hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp) -> None:
    await hass.services.async_call(
        "select", "select_option", {ATTR_ENTITY_ID: SOURCE, "option": "S/PDIF"}, blocking=True
    )
    assert _sets(fake27) == ["/dsp/set/src:0"]
    assert hass.states.get(SOURCE).state == "S/PDIF" and hass.states.get(PLAYER).attributes["source"] == "S/PDIF"
    await _call(hass, "select_source", **{ATTR_INPUT_SOURCE: "Network"})
    assert _sets(fake27)[-1] == "/dsp/set/src:1"
    assert hass.states.get(SOURCE).state == "Network"
    fake27.external_change()  # the front panel: r raised...
    fake27.state["src"]["s"] = 0  # ...for the source
    await until(lambda: hass.states.get(PLAYER).attributes["source"] == "S/PDIF")


@pytest.mark.parametrize("code", [400, 409])
async def test_a_refused_command_changes_nothing(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp, code: int
) -> None:
    fake27.play_track(0)
    await _settle(hass, fake27)
    if code == 409:
        await hass.services.async_call(
            "switch", "turn_on", {ATTR_ENTITY_ID: "switch.dsp_preamp_shutdown"}, blocking=True
        )
        await _settle(hass, fake27)
    else:
        fake27.refuse_all_sets = True
    before = hass.states.get(PLAYER)
    for service in ("media_next_track", "media_seek"):
        with pytest.raises(HomeAssistantError, match="shut down" if code == 409 else r"refused the command \(bad\)"):
            await _call(hass, service, **({ATTR_MEDIA_SEEK_POSITION: 10} if service == "media_seek" else {}))
    with pytest.raises(HomeAssistantError):
        await _call(hass, "select_source", **{ATTR_INPUT_SOURCE: "S/PDIF"})
    after = hass.states.get(PLAYER)
    assert (after.state, after.attributes.get("media_title")) == (before.state, before.attributes.get("media_title"))
    assert fake27.player["t"] == "When Love Comes To Town" and fake27.state["src"]["s"] == 1


# --------------------------------------------------------------------------------- how seldom it is read
async def test_a_playing_track_costs_no_read(hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp) -> None:
    """With push: a track playing on costs no /dsp/np; a track change one."""
    fake27.play_track(0)
    await until(lambda: hass.states.get(PLAYER).state == STATE_PLAYING)
    await _settle(hass, fake27)
    reads = _np(fake27)
    await asyncio.sleep(1.5)  # five of the device's holds, each answered "nothing changed"
    assert _np(fake27) == reads and _c(pushed).wait_ends["timed_out"] >= 3
    fake27.play_track(1)
    await until(lambda: hass.states.get(PLAYER).attributes["media_title"] == "Sweet Sixteen")
    await _settle(hass, fake27)
    assert _np(fake27) == reads + 1


async def test_a_minute_polled_costs_no_read(hass: HomeAssistant, fake27: FakePreamp) -> None:
    """Without push: twenty polls (a minute at 3 s) with the track playing on cost no /dsp/np."""
    fake27.push = False
    fake27.play_track(0)
    entry = await _setup(hass, fake27)
    reads = _np(fake27)
    for _ in range(20):
        await tick(hass)
    assert fake27.requests.count("/dsp/poll/9") >= 21
    assert _np(fake27) == reads
    fake27.play_track(2)
    await tick(hass)
    assert _np(fake27) == reads + 1
    assert hass.states.get(PLAYER).attributes["media_title"] == "The Thrill Is Gone"
    assert _c(entry).part_reads == reads + 1


@pytest.mark.parametrize(("delay", "reads"), [(0.0, 1), (0.2, 2)])
async def test_a_command_costs_one_read(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp, delay: float, reads: int
) -> None:
    """The command's own read of the part; when the player carries it out a moment later (Lyrion), one more for
    that change when it comes. The state is not read: np raises no r."""
    fake27.play_track(0)
    await _settle(hass, fake27)
    fake27.player_delay = delay
    np0, state0 = _np(fake27), fake27.requests.count("/dsp/state")
    await _call(hass, "media_next_track")
    await until(lambda: hass.states.get(PLAYER).attributes["media_title"] == "Sweet Sixteen")
    await _settle(hass, fake27)
    await asyncio.sleep(0.4)
    assert _np(fake27) == np0 + reads
    assert fake27.requests.count("/dsp/state") == state0


# --------------------------------------------------------------------------------- the second model
@pytest.fixture
def speaker_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(models.MODELS, MODEL_NAME, TEST_SPEAKER)


async def _speaker_entry(hass: HomeAssistant, speaker: FakeSpeaker) -> MockConfigEntry:
    e = MockConfigEntry(
        domain=DOMAIN,
        title="Test Speaker",
        data={CONF_HOST: speaker.host, CONF_PORT: speaker.port, CONF_MODEL: MODEL_NAME, CONF_PROTOCOL: "dsp-http"},
        unique_id=f"{speaker.host}:{speaker.port}",
    )
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    return e


async def test_a_second_model_with_a_source_and_no_player(hass: HomeAssistant, speaker_model: None) -> None:
    speaker = FakeSpeaker(source=True)
    await speaker.start()
    try:
        entry = await _speaker_entry(hass, speaker)
        assert sorted(_entities(hass, entry.entry_id)) == [
            "number.test_speaker_volume",
            "select.test_speaker_source",
            "switch.test_speaker_mute",
        ]
        st = hass.states.get("select.test_speaker_source")
        assert (st.state, st.attributes["options"]) == ("Optical", ["Optical", "Bluetooth"])
        await hass.services.async_call(
            "select",
            "select_option",
            {ATTR_ENTITY_ID: "select.test_speaker_source", "option": "Bluetooth"},
            blocking=True,
        )
        assert "/dsp/set/in:1" in speaker.requests
        assert hass.states.get("select.test_speaker_source").state == "Bluetooth"
    finally:
        await speaker.stop()


async def test_a_second_model_with_a_player_and_no_cover(hass: HomeAssistant, speaker_model: None) -> None:
    speaker = FakeSpeaker(player=True)
    await speaker.start()
    try:
        entry = await _speaker_entry(hass, speaker)
        player = "media_player.test_speaker_player"
        assert player in _entities(hass, entry.entry_id)
        st = hass.states.get(player)
        assert (st.name, st.state, st.attributes["media_title"]) == ("Test Speaker Player", STATE_PLAYING, "A Song")
        assert "entity_picture" not in st.attributes and "source_list" not in st.attributes
        assert not st.attributes["supported_features"] & 2048  # no source
        await hass.services.async_call("media_player", "media_pause", {ATTR_ENTITY_ID: player}, blocking=True)
        assert "/dsp/set/pl:2" in speaker.requests  # its own plain key
        assert hass.states.get(player).state == STATE_PAUSED
        await hass.services.async_call("media_player", "media_play", {ATTR_ENTITY_ID: player}, blocking=True)
        assert "/dsp/set/pl:1" in speaker.requests and hass.states.get(player).state == STATE_PLAYING
    finally:
        await speaker.stop()


# --------------------------------------------------------------------------------- diagnostics
async def test_diagnostics_hold_nothing_private(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp
) -> None:
    fake27.set_player(st="Playing", au="http://192.0.2.146:8200/art/1.jpg", c="dlna")
    await until(lambda: hass.states.get(PLAYER).attributes.get("controller") == "upnp")
    diag = await async_get_config_entry_diagnostics(hass, pushed)
    assert diag["push"]["part_reads"] >= 1
    part = diag["last_part"]["src"]["p"]
    assert part["sv"] == "**REDACTED**" and part["au"] == "**REDACTED**"
    assert diag["last_state"]["src"]["p"]["sv"] == "**REDACTED**"
    assert diag["last_part"]["src"]["p"]["t"] == "When Love Comes To Town"  # the rest as it is
    assert diag["last_state"]["lim"]["au"] == fake27.state["lim"]["au"]  # another "au" is left alone
    text = repr(diag)
    assert "192.0.2.145" not in text and "192.0.2.146" not in text and fake27.host not in text
    assert "0200005E0001" not in text


async def test_diagnostics_count_the_reads_over_time(
    hass: HomeAssistant, pushed: MockConfigEntry, fake27: FakePreamp
) -> None:
    fake27.play_track(0)
    await until(lambda: hass.states.get(PLAYER).state == STATE_PLAYING)
    for i in (1, 2):
        fake27.play_track(i)
        await until(lambda i=i: hass.states.get(PLAYER).attributes["media_title"] == fake27.playlist[i]["t"])
    await _settle(hass, fake27)
    diag = await async_get_config_entry_diagnostics(hass, pushed)
    assert diag["push"]["part_reads"] == _np(fake27) == 3
