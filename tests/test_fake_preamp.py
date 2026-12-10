"""The fake preamp itself: it answers as the recorded board did, and as docs/interface.md says."""

from __future__ import annotations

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
