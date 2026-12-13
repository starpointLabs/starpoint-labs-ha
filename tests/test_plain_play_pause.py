"""Plain play and pause (docs/interface.md, section 10): where the state reports src.p.pp (firmware 20.34 on), play
sends np:6 and pause np:7, with no read first, from every state and whoever has the player; never the toggle np:1.
Where pp is absent, 0.4.0's guarded np:1 stays (tests/test_player.py has those cases)."""

from __future__ import annotations

import pytest
from homeassistant.const import STATE_PAUSED, STATE_PLAYING
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs.device import Command
from custom_components.starpoint_labs.protocols import dsp_http
from tests.fake_preamp import FakePreamp
from tests.test_player import PLAYER, _call, _sets, _settle, _setup, short_times, until  # noqa: F401
from tests.test_usb_source import fake71, pushed71  # noqa: F401  (the 20.71 preamp, waited on)

STATES = ("Playing", "Paused", "Buffering", "Idle", "Searching")
CONTROLLERS = {"lms": {}, "dlna": {}, "radio": {"ri": 0, "d": 0.0, "cv": ""}}


def _after(fake: FakePreamp, n: int) -> list[str]:
    """The requests since the n-th, without the waits."""
    return [r for r in fake.requests[n:] if not r.startswith("/dsp/wait/")]


@pytest.mark.parametrize("st", STATES)
@pytest.mark.parametrize("c", list(CONTROLLERS))
async def test_play_and_pause_are_sent_as_they_are(
    hass: HomeAssistant, pushed71: MockConfigEntry, fake71: FakePreamp, c: str, st: str  # noqa: F811
) -> None:
    """From every state, for Lyrion, UPnP and the radio: play is np:6 and pause np:7, the first request each time
    (nothing read before it), and never np:1. The radio with no station on drops both, and the call says so."""
    await _call(hass, "select_source", source="Network")
    fake71.set_player(c=c, st=st, t="A Track", **CONTROLLERS[c])
    await _settle(hass, fake71)
    no_station = c == "radio" and st in ("Idle", "Searching")
    for service, command in (("media_play", "np:6"), ("media_pause", "np:7")):
        n = len(fake71.requests)
        if no_station:
            with pytest.raises(HomeAssistantError) as err:
                await _call(hass, service)
            assert err.value.translation_key == "dropped_no_station"
        else:
            await _call(hass, service)
        assert _after(fake71, n)[0] == f"/dsp/set/{command}", (service, c, st)
    assert not [s for s in _sets(fake71) if s.endswith("np:1")]


async def test_pause_and_play_several_times_in_a_row(
    hass: HomeAssistant, pushed71: MockConfigEntry, fake71: FakePreamp  # noqa: F811
) -> None:
    """Each does only what it says, however often and whatever was read last."""
    await _call(hass, "select_source", source="Network")
    fake71.play_track(0)
    await _settle(hass, fake71)
    for service, shown in (
        ("media_pause", STATE_PAUSED),
        ("media_pause", STATE_PAUSED),
        ("media_play", STATE_PLAYING),
        ("media_play", STATE_PLAYING),
        ("media_pause", STATE_PAUSED),
        ("media_play", STATE_PLAYING),
    ):
        await _call(hass, service)
        await until(lambda shown=shown: hass.states.get(PLAYER).state == shown)
    played = [s.removeprefix("/dsp/set/") for s in _sets(fake71) if "np:" in s]
    assert played == ["np:7", "np:7", "np:6", "np:6", "np:7", "np:6"]
    assert fake71.transport == ["pause", "nothing", "play", "nothing", "pause", "play"]


async def test_older_firmware_keeps_the_guarded_toggle(hass: HomeAssistant) -> None:
    """20.27 has no pp: play from paused is np:1, play while playing sends nothing; never np:6 or np:7."""
    fake = FakePreamp(firmware="20.27")
    fake.hold_s = 0.3
    await fake.start()
    try:
        e = await _setup(hass, fake)
        await until(lambda: fake.held == 1)
        fake.play_track(0)
        await _settle(hass, fake)
        await _call(hass, "media_play")  # already playing: nothing sent
        await _call(hass, "media_pause")
        await until(lambda: hass.states.get(PLAYER).state == STATE_PAUSED)
        await _call(hass, "media_play")
        played = [s.removeprefix("/dsp/set/") for s in _sets(fake) if "np:" in s]
        assert played == ["np:1", "np:1"]
        await hass.config_entries.async_unload(e.entry_id)
    finally:
        await fake.stop()


def test_the_protocol_reads_pp_and_sends_the_plain_keys() -> None:
    assert dsp_http._player({"st": "Playing", "c": "lms", "pp": 1}).plain_play_pause
    assert not dsp_http._player({"st": "Playing", "c": "lms"}).plain_play_pause  # before 20.34
    assert not dsp_http._player({"st": "Playing", "c": "lms", "pp": 0}).plain_play_pause
    # A player's key without plain commands never says so, whatever the reply has
    toggle_only = dsp_http.Key("pl", player=True, actions={"play": "x:1", "pause": "x:1"}, plain_key="pp")
    assert not dsp_http._player({"st": "Playing", "pp": 1}, toggle_only).plain_play_pause
    device = dsp_http.DspHttp().connect("192.0.2.1", 80, session=None)  # type: ignore[arg-type]
    assert device._command(Command("player", action="play", plain=True)) == "np:6"
    assert device._command(Command("player", action="pause", plain=True)) == "np:7"
    assert device._command(Command("player", action="play")) == "np:1"
    with pytest.raises(ValueError):  # no plain stop: never the toggle or anything else in its place
        device._command(Command("player", action="stop", plain=True))
    speaker = dsp_http.DspHttp({"player": toggle_only}).connect("192.0.2.1", 80, session=None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        speaker._command(Command("player", action="play", plain=True))
