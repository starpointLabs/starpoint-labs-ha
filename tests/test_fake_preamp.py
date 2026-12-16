"""The fake preamp itself: it answers as the recorded board did, and as docs/interface.md says."""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from tests.fake_preamp import BAD_REPLY, CORE_NOT_STARTED, FakePreamp, load_recorded


@pytest.fixture
async def fake():
    f = FakePreamp()
    await f.start()
    yield f
    await f.stop()


async def _get(fake: FakePreamp, path: str) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as s, s.get(f"http://{fake.address}{path}") as r:
        return r.status, json.loads(await r.text())


async def test_state_and_poll_match_the_recording(fake: FakePreamp) -> None:
    code, state = await _get(fake, "/dsp/state")
    assert code == 200
    assert state == load_recorded("state.json")
    code, poll = await _get(fake, "/dsp/poll/9")
    assert code == 200
    assert poll == load_recorded("poll_9.json")


async def test_a_command_changes_the_next_state(fake: FakePreamp) -> None:
    r0 = fake.state["r"]
    code, body = await _get(fake, "/dsp/set/master:-31.25")
    assert code == 200 and body == {"r": r0 + 1}
    _, state = await _get(fake, "/dsp/state")
    assert state["mv"] == -31.3  # rounded to 0.1 dB, as the firmware stores it
    assert state["r"] == r0 + 1


async def test_master_is_capped_at_the_max_gain_and_unmutes(fake: FakePreamp) -> None:
    await _get(fake, "/dsp/set/mute:1")
    await _get(fake, "/dsp/set/master:6")
    _, state = await _get(fake, "/dsp/state")
    assert state["mv"] == 0.0  # mg is 0 on the recorded board
    assert state["mu"] == 0


async def test_shut_down_refuses_all_but_power_on(fake: FakePreamp) -> None:
    await _get(fake, "/dsp/set/shutdown:1")
    code, body = await _get(fake, "/dsp/set/mute:1")
    assert (code, body) == (409, {"err": "shutdown"})
    code, body = await _get(fake, "/dsp/set/standby:0")
    assert code == 409
    code, _ = await _get(fake, "/dsp/set/shutdown:0")
    assert code == 200
    _, poll = await _get(fake, "/dsp/poll/9")
    assert poll["sd"] == 0 and poll["sb"] == 0


async def test_bad_commands_and_paths(fake: FakePreamp) -> None:
    assert (await _get(fake, "/dsp/set/nonsense:1")) == (400, {"err": "bad"})
    assert (await _get(fake, "/dsp/set/md.r:5")) == (400, {"err": "bad"})
    assert (await _get(fake, "/dsp/nothing")) == (404, {"err": "not found"})


async def test_modes_and_presets(fake: FakePreamp) -> None:
    await _get(fake, "/dsp/set/o2.t:-3")
    await _get(fake, "/dsp/set/md.r:2")  # never stored: stores the current setup and makes it active
    _, state = await _get(fake, "/dsp/state")
    assert state["md"]["a"] == 1 and state["md"]["u"][1] == 1
    assert state["md"]["t"][1] == [0.0, -3.0, 0.0, 0.0]
    await _get(fake, "/dsp/set/preset:1")
    _, state = await _get(fake, "/dsp/state")
    assert state["a"] == 1
    assert state["og"]["t"] == [0.0, 0.0, 0.0, 0.0]  # preset B has its own groups
    assert state["md"]["a"] == -1


async def test_failure_modes(fake: FakePreamp) -> None:
    fake.mode = CORE_NOT_STARTED
    assert (await _get(fake, "/dsp/state")) == (503, {"err": "core not started"})
    fake.mode = BAD_REPLY
    async with aiohttp.ClientSession() as s, s.get(f"http://{fake.address}/dsp/state") as r:
        assert r.status == 200 and "not a preamp" in await r.text()


async def test_go_away_and_come_back(fake: FakePreamp) -> None:
    await fake.go_away()
    with pytest.raises(aiohttp.ClientConnectionError):
        await _get(fake, "/dsp/poll/9")
    await fake.come_back()
    assert (await _get(fake, "/dsp/poll/9"))[0] == 200


async def test_the_20_08_recording() -> None:
    """Firmware 20.08's replies: the state as recorded, the status with the tag beside the 20.04 keys."""
    fake = FakePreamp(firmware="20.08")
    await fake.start()
    try:
        _, state = await _get(fake, "/dsp/state")
        _, poll = await _get(fake, "/dsp/poll/9")
    finally:
        await fake.stop()
    recorded = load_recorded("state.json", "20.08")
    assert {k: v for k, v in state.items() if k != "w"} == {k: v for k, v in recorded.items() if k != "w"}
    assert {"model", "product", "api", "w", "ws"} <= set(state) and state["id"] == "0200005E0001"
    assert set(poll) == set(load_recorded("poll_9.json", "20.08"))
    for name in ("poll_9.json", "wait_0.json", "wait_2.json"):
        assert "w" in load_recorded(name, "20.08")
    assert load_recorded("wait_2.json", "20.08") == {**load_recorded("poll_9.json", "20.08"), "wa": 2}


async def test_a_wait_s_reply_has_the_recorded_shape() -> None:
    """As tests/recorded/20.08/wait_0.json: the page-9 status with "wa" last; no Accept-Ranges header."""
    fake = FakePreamp(firmware="20.08")
    await fake.start()
    try:
        async with aiohttp.ClientSession() as s, s.get(f"http://{fake.address}/dsp/wait/0") as r:
            body, headers = json.loads(await r.text()), r.headers
    finally:
        await fake.stop()
    recorded = load_recorded("wait_0.json", "20.08")
    assert list(body) == list(recorded) and body["wa"] == 0
    assert "Accept-Ranges" not in headers and headers["Cache-Control"] == "no-store"


# ---------------------------------------------------------------------------------------- the network player (20.27)
@pytest.fixture
async def player():
    f = FakePreamp(firmware="20.27")
    await f.start()
    yield f
    await f.stop()


def _no_tag(body: dict) -> dict:
    return {k: v for k, v in body.items() if k != "w"}


async def test_20_27_answers_as_recorded(player: FakePreamp) -> None:
    _, state = await _get(player, "/dsp/state")
    assert _no_tag(state) == _no_tag(load_recorded("state.json", "20.27"))
    _, poll = await _get(player, "/dsp/poll/9")
    assert _no_tag(poll) == _no_tag(load_recorded("poll_9.json", "20.27"))
    code, np = await _get(player, "/dsp/np")
    assert code == 200
    assert np == load_recorded("np.json", "20.27")
    assert np["src"] == state["src"]  # the same part as in the state


async def test_older_firmware_has_no_player(fake: FakePreamp) -> None:
    code, _ = await _get(fake, "/dsp/np")
    assert code == 404
    _, state = await _get(fake, "/dsp/state")
    assert "p" not in state["src"]  # src.s and src.n, but no player before 20.17
    for cmd in ("np:1", "seek:10"):
        code, body = await _get(fake, f"/dsp/set/{cmd}")
        assert (code, body) == (400, {"err": "bad"})


async def test_nr_moves_with_the_player_not_with_time(player: FakePreamp) -> None:
    player.play_track(0)
    _, a = await _get(player, "/dsp/poll/9")
    _, s1 = await _get(player, "/dsp/np")
    await asyncio.sleep(0.3)
    _, b = await _get(player, "/dsp/poll/9")
    _, s2 = await _get(player, "/dsp/np")
    assert a["nr"] == b["nr"] and a["w"] == b["w"]  # playing on: no change of nr, nor of the tag
    assert s2["src"]["p"]["e"] > s1["src"]["p"]["e"]  # while the position runs on
    player.play_track(1)
    _, c = await _get(player, "/dsp/poll/9")
    assert c["nr"] == b["nr"] + 1 and c["w"] != b["w"]  # a track change moves nr and the tag


async def test_transport_is_a_toggle_and_raises_no_r(player: FakePreamp) -> None:
    player.play_track(0)
    r0 = player.state["r"]
    code, body = await _get(player, "/dsp/set/np:1")
    assert (code, body) == (200, {"r": r0})  # np does not raise r
    assert player.player["st"] == "Paused"
    await _get(player, "/dsp/set/np:1")
    assert player.player["st"] == "Playing"  # the same command plays again
    await _get(player, "/dsp/set/np:2")
    assert player.player["t"] == "Sweet Sixteen"
    await _get(player, "/dsp/set/seek:120.5")
    _, np = await _get(player, "/dsp/np")
    assert 120.4 <= np["src"]["p"]["e"] < 121.5
    await _get(player, "/dsp/set/np:5")
    assert player.player["st"] == "Idle"
    for bad in ("np:4", "np:0", "seek:-1", "seek:90000"):
        code, _ = await _get(player, f"/dsp/set/{bad}")
        assert code == 400, bad
    assert player.state["r"] == r0


async def test_source_raises_r(player: FakePreamp) -> None:
    r0 = player.state["r"]
    code, body = await _get(player, "/dsp/set/src:0")
    assert (code, body) == (200, {"r": r0 + 1})
    _, state = await _get(player, "/dsp/state")
    assert state["src"]["s"] == 0
    code, _ = await _get(player, "/dsp/set/src:3")
    assert code == 400


async def test_radio_steps_stations_and_keeps_a_toggle(player: FakePreamp) -> None:
    player.set_player(c="radio", st="Idle", ri=-1, t="", ar="", al="", d=0.0, cv="")
    await _get(player, "/dsp/set/np:1")  # no station on: kept
    r0 = player.state["r"]
    await _get(player, "/dsp/set/np:2")  # the next station starts... paused, by the kept toggle
    assert player.state["r"] == r0 + 1
    assert (player.player["st"], player.player["t"]) == ("Paused", "Station One")


async def test_player_commands_by_power_state(player: FakePreamp) -> None:
    player.play_track(0)
    await _get(player, "/dsp/set/standby:1")
    code, _ = await _get(player, "/dsp/set/np:1")
    assert code == 200  # standby takes every command
    await _get(player, "/dsp/set/shutdown:1")
    for cmd in ("np:1", "seek:5", "src:0"):
        code, body = await _get(player, f"/dsp/set/{cmd}")
        assert (code, body) == (409, {"err": "shutdown"})
    code, _ = await _get(player, "/dsp/np")
    assert code == 200  # reading goes on


async def test_player_not_started(player: FakePreamp) -> None:
    player.player_started = False
    _, state = await _get(player, "/dsp/state")
    assert "s" in state["src"] and "p" not in state["src"]
    code, _ = await _get(player, "/dsp/set/np:1")
    assert code == 400


# ------------------------------------------------------------------------- USB and plain play and pause (20.71)
@pytest.fixture
async def usb():
    f = FakePreamp(firmware="20.71")
    await f.start()
    yield f
    await f.stop()


async def test_20_71_answers_as_recorded(usb: FakePreamp) -> None:
    _, state = await _get(usb, "/dsp/state")
    assert _no_tag(state) == _no_tag(load_recorded("state.json", "20.71"))
    _, poll = await _get(usb, "/dsp/poll/9")
    assert _no_tag(poll) == _no_tag(load_recorded("poll_9.json", "20.71"))
    _, np = await _get(usb, "/dsp/np")
    assert np == load_recorded("np.json", "20.71")
    assert list(np["src"]) == ["s", "tone", "n", "u", "p"]  # the firmware's order
    assert np["src"]["u"] == {"c": 1, "s": 0, "r": 48000, "p": 0, "n": "Not streaming"}
    assert np["src"]["p"]["pp"] == 1


async def test_the_usb_part_moves_neither_r_nor_nr(usb: FakePreamp) -> None:
    _, before = await _get(usb, "/dsp/poll/9")
    usb.set_usb(s=1, r=96000)
    _, after = await _get(usb, "/dsp/poll/9")
    assert after == before  # nothing in the status, nor its tag
    _, np = await _get(usb, "/dsp/np")
    assert np["src"]["u"] == {"c": 1, "s": 1, "r": 96000, "p": 1, "n": "96 kHz · 24-bit"}  # USB chosen: plays
    usb.set_usb(c=0)
    _, np = await _get(usb, "/dsp/np")
    assert np["src"]["u"]["n"] == "No computer" and np["src"]["u"]["c"] == 0


async def test_src_3_is_taken_with_no_computer_and_in_standby(usb: FakePreamp) -> None:
    await _get(usb, "/dsp/set/src:0")
    usb.set_usb(c=0)
    await _get(usb, "/dsp/set/standby:1")
    r0 = usb.state["r"]
    code, body = await _get(usb, "/dsp/set/src:3")
    assert (code, body) == (200, {"r": r0 + 1})
    assert usb.state["src"]["s"] == 3
    for cmd, s in (("src:2", 0), ("src:2", 1), ("src:2", 3)):  # the step: S/PDIF, Network, USB
        await _get(usb, f"/dsp/set/{cmd}")
        assert usb.state["src"]["s"] == s
    await _get(usb, "/dsp/set/shutdown:1")
    code, body = await _get(usb, "/dsp/set/src:3")
    assert (code, body) == (409, {"err": "shutdown"})
    _, state = await _get(usb, "/dsp/state")
    assert state["src"]["u"]["c"] == 0  # shut down: the device has left the computer
    code, _ = await _get(usb, "/dsp/set/src:4")
    assert code == 409


async def test_choosing_usb_stops_the_player(usb: FakePreamp) -> None:
    await _get(usb, "/dsp/set/src:1")
    usb.play_track(0)
    nr = usb.state["nr"]
    await _get(usb, "/dsp/set/src:3")
    assert usb.player["st"] == "Idle" and usb.state["nr"] > nr


async def test_plain_play_and_pause_do_only_what_they_say(usb: FakePreamp) -> None:
    usb.play_track(0)
    r0 = usb.state["r"]
    code, body = await _get(usb, "/dsp/set/np:6")
    assert (code, body) == (200, {"r": r0, "ok": 1})
    assert usb.player["st"] == "Playing" and usb.transport[-1] == "nothing"  # already playing
    await _get(usb, "/dsp/set/np:7")
    assert usb.player["st"] == "Paused"
    await _get(usb, "/dsp/set/np:7")
    assert usb.player["st"] == "Paused" and usb.transport[-1] == "nothing"
    await _get(usb, "/dsp/set/np:6")
    assert usb.player["st"] == "Playing"
    assert usb.state["r"] == r0


async def test_a_command_that_cannot_be_carried_out_is_dropped(usb: FakePreamp) -> None:
    usb.set_player(sv="")  # no Lyrion server
    code, body = await _get(usb, "/dsp/set/np:6")
    assert (code, body["ok"], body["why"]) == (200, 0, "no Lyrion server")
    usb.set_player(c="radio", st="Idle", ri=-1, t="", ar="", al="", d=0.0, cv="")
    _, body = await _get(usb, "/dsp/set/np:1")
    assert (body["ok"], body["why"]) == (0, "no station on")
    await _get(usb, "/dsp/set/np:2")  # the next station starts playing: nothing was kept
    assert usb.player["st"] == "Playing"
    _, body = await _get(usb, "/dsp/set/seek:10")
    assert (body["ok"], body["why"]) == (0, "a live stream")
    _, body = await _get(usb, "/dsp/set/mute:1")
    assert "ok" not in body  # no np or seek: as before


async def test_20_27_has_no_plain_keys(player: FakePreamp) -> None:
    player.play_track(0)
    for cmd in ("np:6", "np:7"):
        code, body = await _get(player, f"/dsp/set/{cmd}")
        assert (code, body) == (400, {"err": "bad"})
    _, np = await _get(player, "/dsp/np")
    assert "u" not in np["src"] and "pp" not in np["src"]["p"]


# ------------------------------------------------------------------------- the USB part announced (20.76 on: 20.81)
@pytest.fixture
async def usb81():
    f = FakePreamp(firmware="20.81")
    f.usb_gap_s = 0.3  # the firmware's second, shorter
    await f.start()
    yield f
    await f.stop()


async def test_20_81_answers_as_recorded(usb81: FakePreamp) -> None:
    _, state = await _get(usb81, "/dsp/state")
    assert _no_tag(state) == _no_tag(load_recorded("state.json", "20.81"))
    _, poll = await _get(usb81, "/dsp/poll/9")
    assert _no_tag(poll) == _no_tag(load_recorded("poll_9.json", "20.81"))
    _, np = await _get(usb81, "/dsp/np")
    assert np == load_recorded("np.json", "20.81")
    assert list(np["src"]) == ["s", "tone", "n", "usbfs", "u", "p"]  # the firmware's order
    assert np["src"]["usbfs"] == 1
    assert np["src"]["u"] == {"c": 1, "s": 1, "r": 192000, "p": 1, "n": "192 kHz · 24-bit"}
    assert usb81.usb_raises == 0  # the first state is no change


async def test_a_usb_change_raises_nr_and_not_r(usb81: FakePreamp) -> None:
    r0, nr0 = usb81.state["r"], usb81.state["nr"]
    usb81.set_usb(s=0)  # the stream stops
    _, poll = await _get(usb81, "/dsp/poll/9")
    assert (poll["r"], poll["nr"]) == (r0, nr0 + 1)
    _, np = await _get(usb81, "/dsp/np")
    assert np["nr"] == nr0 + 1 and np["src"]["u"]["n"] == "Not streaming"


async def test_one_raise_a_second_and_the_last_state_announced(usb81: FakePreamp) -> None:
    nr0 = usb81.state["nr"]
    usb81.set_usb(s=0)  # raised at once
    for rate in (44100, 48000, 96000):  # inside the second: held back, announced together when it is over
        usb81.set_usb(s=1, r=rate)
    assert usb81.state["nr"] == nr0 + 1
    await asyncio.sleep(0.45)
    assert usb81.state["nr"] == nr0 + 2 and usb81.usb_raises == 2
    _, np = await _get(usb81, "/dsp/np")
    assert np["src"]["u"]["n"] == "96 kHz · 24-bit"  # the latest state


async def test_a_change_undone_inside_the_second_raises_nothing(usb81: FakePreamp) -> None:
    usb81.set_usb(s=0)
    nr = usb81.state["nr"]
    usb81.set_usb(s=1)  # inside the second ...
    usb81.set_usb(s=0)  # ... and back: the announced state is the state
    await asyncio.sleep(0.45)
    assert usb81.state["nr"] == nr


async def test_power_and_source_changes_of_the_usb_part_are_announced(usb81: FakePreamp) -> None:
    usb81.usb_gap_s = 0.0
    nr = usb81.state["nr"]
    await _get(usb81, "/dsp/set/src:1")  # USB no longer plays (u.p)
    assert usb81.state["nr"] == nr + 1
    await _get(usb81, "/dsp/set/shutdown:1")  # the device leaves the computer (u.c)
    assert usb81.state["nr"] == nr + 2


async def test_20_71_announces_no_usb_change(usb: FakePreamp) -> None:
    nr = usb.state["nr"]
    usb.set_usb(s=1, r=96000)
    await asyncio.sleep(0.05)
    assert usb.state["nr"] == nr and usb.usb_raises == 0


# ------------------------------------------------------------------------- recording over USB (20.82 on: 21.07)
@pytest.fixture
async def rec107():
    f = FakePreamp(firmware="21.07")
    f.usb_gap_s = 0.3  # the firmware's second, shorter
    await f.start()
    yield f
    await f.stop()


async def test_21_07_answers_as_recorded(rec107: FakePreamp) -> None:
    _, state = await _get(rec107, "/dsp/state")
    assert _no_tag(state) == _no_tag(load_recorded("state.json", "21.07"))
    _, poll = await _get(rec107, "/dsp/poll/9")
    assert _no_tag(poll) == _no_tag(load_recorded("poll_9.json", "21.07"))
    _, np = await _get(rec107, "/dsp/np")
    assert np == load_recorded("np.json", "21.07")
    assert list(np["src"]["u"]) == ["c", "s", "r", "p", "n", "i"]  # the firmware's order; no iw while i is not 2
    assert np["src"]["u"]["i"] == 0
    assert rec107.usb_raises == 0


PLAYER_192, PLAYER_44 = "the network player plays at 192000 Hz", "the network player plays at 44100 Hz"


async def test_a_recording_raises_nr_and_not_r(rec107: FakePreamp) -> None:
    """Each change of i, or of iw's text, raises nr (one a second at most); r never moves. iw only while i is 2."""
    r0, nr0 = rec107.state["r"], rec107.state["nr"]
    steps = [
        ({"i": 1, "r": 48000}, {"i": 1}),
        ({"i": 2, "iw": PLAYER_192}, {"i": 2, "iw": PLAYER_192}),
        ({"iw": PLAYER_44}, {"i": 2, "iw": PLAYER_44}),
        ({"i": 1}, {"i": 1}),
        ({"i": 0}, {"i": 0}),
    ]
    for n, (keys, shown) in enumerate(steps, 1):
        await asyncio.sleep(0.3)
        rec107.set_usb(**keys)
        _, np = await _get(rec107, "/dsp/np")
        u = np["src"]["u"]
        assert {k: u[k] for k in ("i", "iw") if k in u} == shown
        assert (np["nr"], rec107.state["r"]) == (nr0 + n, r0)


async def test_a_recording_in_standby_is_silent(rec107: FakePreamp) -> None:
    """Standby: i 2, "standby" (announced); at the wake i 1 again. Shut down: the device leaves the computer, i 0."""
    rec107.set_usb(i=1)
    await asyncio.sleep(0.3)
    nr = rec107.state["nr"]
    code, _ = await _get(rec107, "/dsp/set/standby:1")
    assert code == 200
    _, np = await _get(rec107, "/dsp/np")
    assert (np["nr"], np["src"]["u"]["i"], np["src"]["u"]["iw"]) == (nr + 1, 2, "standby")
    await asyncio.sleep(0.3)
    await _get(rec107, "/dsp/set/standby:0")
    _, np = await _get(rec107, "/dsp/np")
    assert (np["nr"], np["src"]["u"]["i"], "iw" in np["src"]["u"]) == (nr + 2, 1, False)
    await asyncio.sleep(0.3)
    await _get(rec107, "/dsp/set/shutdown:1")
    _, np = await _get(rec107, "/dsp/np")
    assert (np["src"]["u"]["c"], np["src"]["u"]["i"]) == (0, 0)


def test_older_firmware_reports_no_recording() -> None:
    f = FakePreamp(firmware="20.81")
    assert "i" not in f.usb_reply()
    with pytest.raises(ValueError):
        f.set_usb(i=1)
