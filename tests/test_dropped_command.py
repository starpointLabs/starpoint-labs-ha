"""A transport command the player drops (firmware 20.34 on: ``"ok":0`` and ``"why"`` in the answer, HTTP 200,
docs/interface.md, section 10) fails the call in Home Assistant with the firmware's reason, as a translated message;
``"ok":1`` and an answer without ``ok`` (older firmware) succeed as before. Against the fake preamp."""

from __future__ import annotations

import pytest
from homeassistant.components.media_player import ATTR_MEDIA_SEEK_POSITION
from homeassistant.const import STATE_IDLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs.device import (
    DROPPED_LIVE_STREAM,
    DROPPED_NO_SERVER,
    DROPPED_NO_STATION,
    Command,
    DeviceDroppedError,
)
from custom_components.starpoint_labs.protocols.dsp_http import DspHttp
from tests.fake_preamp import FakePreamp
from tests.test_player import (  # noqa: F401  (short_times: the same short waits as the player's tests)
    PLAYER,
    _c,
    _call,
    _np,
    _sets,
    _settle,
    _setup,
    short_times,
    until,
)

# As Home Assistant shows them (it leaves out a message's last full stop)
NO_SERVER = "The DSP Preamp did not carry out the command: no Lyrion server is connected"
NO_STATION = "The DSP Preamp did not carry out the command: no radio station is on"
LIVE = "The DSP Preamp cannot seek in a live stream"


@pytest.fixture
async def fake81():
    f = FakePreamp(firmware="20.81")
    f.hold_s = 0.3
    await f.start()
    yield f
    await f.stop()


@pytest.fixture
async def pushed81(hass: HomeAssistant, fake81: FakePreamp) -> MockConfigEntry:
    e = await _setup(hass, fake81)
    await until(lambda: fake81.held == 1)
    return e


async def _dropped(hass: HomeAssistant, service: str, **data) -> HomeAssistantError:
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, service, **data)
    return err.value


@pytest.mark.parametrize(
    ("service", "data", "sent"),
    [
        ("media_play", {}, "np:6"),
        ("media_pause", {}, "np:7"),
        ("media_stop", {}, "np:5"),
        ("media_next_track", {}, "np:2"),
        ("media_previous_track", {}, "np:3"),
        ("media_seek", {ATTR_MEDIA_SEEK_POSITION: 30}, "seek:30.0"),
    ],
)
async def test_no_lyrion_server(
    hass: HomeAssistant, pushed81: MockConfigEntry, fake81: FakePreamp, service: str, data: dict, sent: str
) -> None:
    """Lyrion with no server connected: every transport command is dropped, and the call fails with the reason in
    the user's language. Nothing changes, and nothing is read for it."""
    fake81.set_player(c="lms", sv="")
    await _settle(hass, fake81)
    nps, states = _np(fake81), _c(pushed81).state_reads
    err = await _dropped(hass, service, **data)
    assert _sets(fake81)[-1] == f"/dsp/set/{sent}"
    assert fake81.transport[-1] == "dropped"
    assert err.translation_key == "dropped_no_server"
    assert err.translation_placeholders == {"name": "DSP Preamp", "reason": "no Lyrion server"}
    assert str(err) == NO_SERVER
    assert (_np(fake81), _c(pushed81).state_reads) == (nps, states)
    assert hass.states.get(PLAYER).state == STATE_IDLE


@pytest.mark.parametrize(("service", "sent"), [("media_play", "np:6"), ("media_pause", "np:7")])
async def test_no_station_on(
    hass: HomeAssistant, pushed81: MockConfigEntry, fake81: FakePreamp, service: str, sent: str
) -> None:
    fake81.set_player(c="radio", st="Idle", ri=-1, t="", ar="", al="", d=0.0, cv="")
    await _settle(hass, fake81)
    err = await _dropped(hass, service)
    assert _sets(fake81)[-1] == f"/dsp/set/{sent}"
    assert err.translation_key == "dropped_no_station" and err.translation_placeholders["reason"] == "no station on"
    assert str(err) == NO_STATION


async def test_a_live_stream(hass: HomeAssistant, pushed81: MockConfigEntry, fake81: FakePreamp) -> None:
    """The media player offers no seek while the radio plays; a seek that reaches the device all the same (the
    station started between the user's view and the call) fails with the reason."""
    fake81.set_player(c="radio", st="Playing", ri=0, t="Station One", ar="", al="", d=0.0, cv="")
    await _settle(hass, fake81)
    with pytest.raises(HomeAssistantError) as err:
        await _c(pushed81).async_command(Command("player", 30.0, action="seek"))
    assert _sets(fake81)[-1] == "/dsp/set/seek:30.0"
    assert err.value.translation_key == "dropped_live_stream" and str(err.value) == LIVE


async def test_a_reason_the_integration_does_not_know(
    hass: HomeAssistant, pushed81: MockConfigEntry, fake81: FakePreamp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later firmware's reason: shown in its own words; none at all: a message without one."""
    monkeypatch.setattr(fake81, "_dropped", lambda c: "the server is updating")
    err = await _dropped(hass, "media_next_track")
    assert err.translation_key == "dropped" and err.translation_placeholders["reason"] == "the server is updating"
    assert str(err) == "The DSP Preamp did not carry out the command (the server is updating)"
    monkeypatch.setattr(fake81, "_dropped", lambda c: " ")
    err = await _dropped(hass, "media_next_track")
    assert err.translation_key == "dropped_no_reason"
    assert str(err) == "The DSP Preamp did not carry out the command now"


async def test_ok_1_succeeds(hass: HomeAssistant, pushed81: MockConfigEntry, fake81: FakePreamp) -> None:
    """Lyrion with its server (as recorded): taken, "ok":1, and the player's part read once after, as before."""
    fake81.set_player(c="lms")
    await _settle(hass, fake81)
    nps = _np(fake81)
    await _call(hass, "media_next_track")
    assert _sets(fake81)[-1] == "/dsp/set/np:2" and fake81.transport[-1] == "next"
    await until(lambda: hass.states.get(PLAYER).attributes.get("media_title") == "Sweet Sixteen")
    assert _np(fake81) >= nps + 1


async def test_older_firmware_without_ok_succeeds(hass: HomeAssistant) -> None:
    """20.27 answers with no ok: the call succeeds, whatever the player then does (it keeps the command)."""
    fake = FakePreamp(firmware="20.27")
    fake.hold_s = 0.3
    await fake.start()
    try:
        e = await _setup(hass, fake)
        await until(lambda: fake.held == 1)
        fake.set_player(sv="")
        await _settle(hass, fake)
        await _call(hass, "media_next_track")
        assert _sets(fake)[-1] == "/dsp/set/np:2" and "dropped" not in fake.transport
        await hass.config_entries.async_unload(e.entry_id)
    finally:
        await fake.stop()


# ------------------------------------------------------------------------------------------- the protocol alone
@pytest.mark.parametrize(
    ("player", "command", "why", "reason"),
    [
        ({"c": "lms", "sv": ""}, Command("player", action="next"), DROPPED_NO_SERVER, "no Lyrion server"),
        ({"c": "lms", "sv": ""}, Command("player", 5.0, action="seek"), DROPPED_NO_SERVER, "no Lyrion server"),
        (
            {"c": "radio", "st": "Idle"},
            Command("player", action="play", plain=True),
            DROPPED_NO_STATION,
            "no station on",
        ),
        ({"c": "radio", "st": "Playing"}, Command("player", 5.0, action="seek"), DROPPED_LIVE_STREAM, "a live stream"),
    ],
)
async def test_the_protocol_raises_dropped(
    hass: HomeAssistant, fake81: FakePreamp, player: dict, command: Command, why: str, reason: str
) -> None:
    device = DspHttp().connect(fake81.host, fake81.port, async_get_clientsession(hass))
    fake81.set_player(**player)
    with pytest.raises(DeviceDroppedError) as err:
        await device.send(command)
    assert (err.value.why, err.value.reason) == (why, reason)
    fake81.set_player(c="lms", sv="192.0.2.145", st="Idle")
    assert await device.send(Command("player", action="next")) == fake81.state["r"]  # "ok":1
    assert await device.send(Command("mute", True)) == fake81.state["r"]  # no ok: not a transport command
