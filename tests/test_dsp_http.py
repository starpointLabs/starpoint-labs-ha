"""The dsp-http protocol module (custom_components/starpoint_labs/protocols/dsp_http.py) against the fake preamp."""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import aiohttp
import pytest

from custom_components.starpoint_labs.device import (
    Command,
    DeviceBadReplyError,
    DeviceBusyError,
    DeviceNoPushError,
    DeviceOfflineError,
    DeviceRefusedError,
    DeviceUnsupportedError,
    PlayerInfo,
    WaitEnd,
)
from custom_components.starpoint_labs.protocols import dsp_http
from custom_components.starpoint_labs.protocols.dsp_http import DspHttp, DspHttpDevice, Key, encode_name, identify
from tests.fake_preamp import BAD_REPLY, CORE_NOT_STARTED, DROP, HANG, FakePreamp

COMPONENT = Path(__file__).parents[1] / "custom_components" / "starpoint_labs"
# The modules with no Home Assistant in them: the device interface, the functions, the protocols, the registry.
NO_HA = {"device", "functions", "protocols/__init__", "protocols/dsp_http", "models"}
DSP_PREAMP = DspHttp()


@pytest.fixture
async def fake():
    f = FakePreamp()
    await f.start()
    yield f
    await f.stop()


@pytest.fixture
async def session():
    async with aiohttp.ClientSession() as s:
        yield s


@pytest.fixture
async def client(fake: FakePreamp, session: aiohttp.ClientSession) -> DspHttpDevice:
    return DSP_PREAMP.connect(fake.host, fake.port, session, timeout=1.0)


def _imports(module: str) -> tuple[list[str], list[str]]:
    """Absolute imports, and relative ones resolved to paths inside the component ("protocols/dsp_http")."""
    path = COMPONENT / f"{module}.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    absolute = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    relative = []
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            if n.level == 0:
                absolute.append(n.module or "")
                continue
            base = Path(module).parent
            for _ in range(n.level - 1):
                base = base.parent
            targets = [n.module] if n.module else [a.name for a in n.names]
            for t in targets:
                p = (base / t.replace(".", "/")).as_posix().removeprefix("./")
                relative.append(f"{p}/__init__" if (COMPONENT / p).is_dir() else p)
    return absolute, relative


def test_the_protocol_and_the_interface_have_no_home_assistant_in_them() -> None:
    for module in NO_HA:
        absolute, relative = _imports(module)
        assert not [n for n in absolute if n.startswith("homeassistant")], module
        assert set(relative) <= NO_HA, (module, relative)


async def test_state_from_the_recording(client: DspHttpDevice) -> None:
    st = await client.read_state()
    assert st.revision == 741176497
    assert dict(st.values) == {
        "volume": -30.0,
        "mute": 0,
        "preset": 0,
        "group_trim": [0.0, 0.0, 0.0, 0.0],
        "group_mute": [0, 0, 0, 0],
        "group_name": ["GROUP 1", "GROUP 2", "GROUP 3", "GROUP 4"],
        "mode": -1,  # no mode recalled
        "mode_name": None,
    }
    assert dict(st.options) == {"mode": 4}
    assert (st.firmware, st.device_id, st.model, st.product, st.api) == ("20.04", "", None, None, None)


async def test_status_from_the_recording(client: DspHttpDevice, fake: FakePreamp) -> None:
    ps = await client.read_status()
    assert ps.revision == 741176497
    assert dict(ps.values) == {"standby": 0, "shutdown": 0, "input_signal": 0, "input_format": "No signal"}
    assert fake.requests == ["/dsp/poll/9"]  # never a page that keeps meters running


def _v(r, f, n=None):
    v = r.values[f]
    return v if n is None else v[n - 1]


@pytest.mark.parametrize(
    ("command", "path", "check"),
    [
        (Command("volume", -42.5), "/dsp/set/master:-42.50", lambda s, p: _v(s, "volume") == -42.5),
        (Command("mute", True), "/dsp/set/mute:1", lambda s, p: _v(s, "mute") == 1),
        (Command("standby", True), "/dsp/set/standby:1", lambda s, p: _v(p, "standby") == 1),
        (Command("shutdown", True), "/dsp/set/shutdown:1", lambda s, p: _v(p, "shutdown") == 1),
        (Command("preset", 1), "/dsp/set/preset:1", lambda s, p: _v(s, "preset") == 1),
        (Command("group_trim", -4.5, 3), "/dsp/set/o3.t:-4.5", lambda s, p: _v(s, "group_trim", 3) == -4.5),
        (Command("group_mute", True, 4), "/dsp/set/o4.m:1", lambda s, p: _v(s, "group_mute", 4) == 1),
        (Command("mode", 1), "/dsp/set/md.r:2", lambda s, p: _v(s, "mode") == 1 and _v(s, "mode_name") == "MODE 2"),
    ],
)
async def test_commands(client: DspHttpDevice, fake: FakePreamp, command, path, check) -> None:
    before = (await client.read_state()).revision
    r = await client.send(command)
    assert fake.requests[-1] == path
    st = await client.read_state()
    assert check(st, await client.read_status())
    assert r == st.revision == before + 1


async def test_commands_switch_back(client: DspHttpDevice) -> None:
    for name in ("mute", "standby"):
        await client.send(Command(name, True))
        await client.send(Command(name, False))
    await client.send(Command("group_mute", True, 1))
    await client.send(Command("group_mute", False, 1))
    st, ps = await client.read_state(), await client.read_status()
    assert _v(st, "mute") == 0 and _v(ps, "standby") == 0 and _v(st, "group_mute", 1) == 0


async def test_several_commands_in_one_request(client: DspHttpDevice, fake: FakePreamp) -> None:
    await client.send(Command("mute", True), Command("group_mute", True, 2))
    assert fake.requests == ["/dsp/set/mute:1,o2.m:1"]


async def test_shut_down_refuses_commands(client: DspHttpDevice) -> None:
    await client.send(Command("shutdown", True))
    with pytest.raises(DeviceRefusedError) as exc:
        await client.send(Command("volume", -20))
    assert exc.value.status == 409 and exc.value.shut_down
    await client.send(Command("shutdown", False))
    assert (await client.read_status()).values["shutdown"] == 0


async def test_bad_command_is_refused(client: DspHttpDevice, fake: FakePreamp) -> None:
    fake.refuse_all_sets = True
    with pytest.raises(DeviceRefusedError) as exc:
        await client.send(Command("mute", True))
    assert exc.value.status == 400 and exc.value.reason == "bad" and not exc.value.shut_down


async def test_offline(client: DspHttpDevice, fake: FakePreamp) -> None:
    await fake.go_away()
    with pytest.raises(DeviceOfflineError):
        await client.read_status()
    await fake.come_back()
    assert (await client.read_status()).revision == 741176497


async def test_dropped_connection_is_offline(client: DspHttpDevice, fake: FakePreamp) -> None:
    fake.mode = DROP
    with pytest.raises(DeviceOfflineError):
        await client.read_status()


async def test_a_dropped_connection_is_tried_once_more(client: DspHttpDevice, fake: FakePreamp) -> None:
    fake.drop_next = 1
    assert (await client.read_status()).revision == 741176497
    assert fake.requests == ["/dsp/poll/9", "/dsp/poll/9"]
    fake.drop_next = 1
    await client.send(Command("mute", True))  # a command too: it sets an absolute value
    assert (await client.read_state()).values["mute"] == 1


async def test_timeout_is_offline(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    fake.mode = HANG
    c = DSP_PREAMP.connect(fake.host, fake.port, session, timeout=0.2)
    with pytest.raises(DeviceOfflineError, match="no answer"):
        await c.read_status()


async def test_core_not_started_is_busy(client: DspHttpDevice, fake: FakePreamp) -> None:
    fake.mode = CORE_NOT_STARTED
    with pytest.raises(DeviceBusyError):
        await client.read_state()


async def test_not_a_preamp(client: DspHttpDevice, fake: FakePreamp) -> None:
    fake.mode = BAD_REPLY
    with pytest.raises(DeviceBadReplyError):
        await client.read_state()


async def test_json_without_the_keys_is_a_bad_reply(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    fake.state = {"hello": 1}
    c = DSP_PREAMP.connect(fake.host, fake.port, session)
    with pytest.raises(DeviceBadReplyError):
        await c.read_status()


async def test_unknown_path_is_a_bad_reply(client: DspHttpDevice) -> None:
    with pytest.raises(DeviceBadReplyError, match="404"):
        await client._get("/dsp/nothing")


async def test_one_request_at_a_time(client: DspHttpDevice, fake: FakePreamp) -> None:
    fake.delay = 0.02
    await asyncio.gather(
        *(client.read_status() for _ in range(8)), client.read_state(), client.send(Command("mute", True))
    )
    assert fake.max_in_flight == 1
    assert len(fake.requests) == 10


async def test_arguments_are_checked(client: DspHttpDevice, fake: FakePreamp) -> None:
    for bad in (
        Command("group_trim", 0, 0),
        Command("group_mute", True),
        Command("mute", True, 1),
        Command("mode", -1),
        Command("preset", "B"),
        Command("group_name", "x", 1),  # a reading: no command
        Command("volume", float("nan")),
        Command("no such command", 1),
    ):
        with pytest.raises(ValueError):
            await client.send(bad)
    with pytest.raises(ValueError):  # a good command beside a bad one: nothing is sent
        await client.send(Command("mute", True), Command("mode", -2))
    with pytest.raises(ValueError):
        await client.send()
    assert fake.requests == []


def test_encode_name() -> None:
    assert encode_name('a %/&+,:"éb') == "6120252f262b2c3a2262"  # é dropped, as the preamp's page does
    assert encode_name("Sub") == "537562"


def test_base_url() -> None:
    session = object()
    assert DSP_PREAMP.connect("dsp-preamp.local", 80, session).base_url == "http://dsp-preamp.local"  # type: ignore[arg-type]
    assert DSP_PREAMP.connect("fe80::1", 8080, session).base_url == "http://[fe80::1]:8080"  # type: ignore[arg-type]


def test_private_keys() -> None:
    assert DSP_PREAMP.connect("x", 80, object()).private_keys == {"id", "lic"}  # type: ignore[arg-type]


# ------------------------------------------------------------------------------------------- identify
async def test_identify_a_preamp_that_names_no_model(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    """Firmware 20.04 and 20.05: no "model"; the DSP Preamp's keys make it one."""
    ident = await identify(fake.host, fake.port, session)
    assert (ident.model, ident.reported, ident.api, ident.firmware, ident.device_id) == (
        "dsp-preamp",
        False,
        None,
        "20.04",
        "",
    )
    assert fake.requests == ["/dsp/state"]


async def test_identify_a_preamp_that_names_its_model(session: aiohttp.ClientSession) -> None:
    """Firmware 20.06 on: "model" and "api" in the state, and a device ID."""
    fake = FakePreamp(report_model=True)
    fake.state["id"] = "020000A1B2C3"
    await fake.start()
    try:
        ident = await identify(fake.host, fake.port, session)
    finally:
        await fake.stop()
    assert (ident.model, ident.reported, ident.api, ident.device_id) == ("dsp-preamp", True, 1, "020000A1B2C3")


async def test_identify_another_model(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    fake.state["model"] = "mystery-box"
    ident = await identify(fake.host, fake.port, session)
    assert ident.model == "mystery-box" and ident.reported


async def test_identify_json_that_is_no_device(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    fake.state = {"hello": "world", "r": 1}
    with pytest.raises(DeviceBadReplyError):
        await identify(fake.host, fake.port, session)


async def test_identify_a_bad_api(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    fake.state["model"], fake.state["api"] = "dsp-preamp", "one"
    with pytest.raises(DeviceBadReplyError):
        await identify(fake.host, fake.port, session)


def test_the_protocol_is_named() -> None:
    assert DSP_PREAMP.name == dsp_http.NAME == "dsp-http"


async def test_identify_reads_the_product(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    """Firmware 20.06 on: "product" beside "model"; an empty one is no name."""
    fake.state.update(model="dsp-preamp", api=1, product="DSP Preamp")
    ident = await identify(fake.host, fake.port, session)
    assert ident.product == "DSP Preamp"
    fake.state["product"] = "  "
    assert (await identify(fake.host, fake.port, session)).product is None


async def test_an_api_too_new_is_refused_at_each_state(fake: FakePreamp, client: DspHttpDevice) -> None:
    fake.state.update(model="dsp-preamp", api=2)
    with pytest.raises(DeviceUnsupportedError) as exc:
        await client.read_state()
    assert exc.value.model == "dsp-preamp"


async def test_a_model_s_own_keys(fake: FakePreamp, session: aiohttp.ClientSession) -> None:
    """Another model gives its own keys as data; the rest stay the defaults."""
    fake.state["vol"] = -7.0
    device = DspHttp({"volume": Key("vol", command="vol:{value:.1f}")}).connect(fake.host, fake.port, session)
    st = await device.read_state()
    assert st.values["volume"] == -7.0 and st.values["mute"] == 0
    with pytest.raises(DeviceRefusedError):  # the fake preamp has no "vol" command: the request was vol:-3.0
        await device.send(Command("volume", -3))
    assert fake.requests[-1] == "/dsp/set/vol:-3.0"


async def test_missing_keys_give_no_value(fake: FakePreamp, client: DspHttpDevice) -> None:
    fake.edit_state = lambda out: [out.pop("md"), out.pop("og")]
    st = await client.read_state()
    assert set(st.values) == {"volume", "mute", "preset"} and dict(st.options) == {}


def test_reserved_and_unknown_ids_are_refused() -> None:
    with pytest.raises(ValueError, match="reserved"):
        DspHttp({"bass": Key("bs", command="bass:{value}")})
    with pytest.raises(ValueError, match="no function"):
        DspHttp({"loudness": Key("ld")})


async def test_board_1_on_firmware_20_08(session: aiohttp.ClientSession) -> None:
    """The replies recorded from board 1 on 20.08 (tests/recorded/20.08): the model, product, interface version
    and device ID it reports, and every function the DSP Preamp has."""
    fake = FakePreamp(firmware="20.08")
    await fake.start()
    try:
        ident = await identify(fake.host, fake.port, session)
        device = DSP_PREAMP.connect(fake.host, fake.port, session)
        state, status = await device.read_state(), await device.read_status()
    finally:
        await fake.stop()
    assert (ident.model, ident.product, ident.reported, ident.api, ident.device_id, ident.firmware) == (
        "dsp-preamp",
        "DSP Preamp",
        True,
        1,
        "0200005E0001",
        "20.08",
    )
    assert (state.model, state.product, state.api, state.firmware) == ("dsp-preamp", "DSP Preamp", 1, "20.08")
    # Every function but the source, the player and USB: 20.08 reports src.s, but has no player behind "Network"
    no_player = {"source", "player", "usb_format", "usb_recording"}
    assert set(state.values) | set(status.values) == set(dsp_http.DEFAULT_KEYS) - no_player
    assert state.values["volume"] == -34.5 and status.values["input_format"] == "No signal"


# ------------------------------------------------------------------------------------------- push: /dsp/wait
@pytest.fixture
async def fake20():
    f = FakePreamp(firmware="20.08")
    f.hold_s = 0.3
    await f.start()
    yield f
    await f.stop()


async def test_the_state_and_status_carry_the_tag_and_the_hold(fake20: FakePreamp, session) -> None:
    device = DSP_PREAMP.connect(fake20.host, fake20.port, session)
    state, status = await device.read_state(), await device.read_status()
    assert state.hold == 0.3 and state.token == status.token == fake20.tag()
    old = FakePreamp()  # 20.04: neither
    await old.start()
    try:
        device = DSP_PREAMP.connect(old.host, old.port, session)
        state, status = await device.read_state(), await device.read_status()
    finally:
        await old.stop()
    assert state.hold is None and state.token is None and status.token is None


async def test_each_ending_of_a_wait(fake20: FakePreamp, session) -> None:
    device = DSP_PREAMP.connect(fake20.host, fake20.port, session)
    tag = fake20.tag()
    change = await device.wait_for_change("nonsense", 2.0)
    assert change.end is WaitEnd.NOW and change.status.token == tag
    change = await device.wait_for_change(tag, 2.0)  # nothing changes: the device's own 0.3 s
    assert change.end is WaitEnd.TIMED_OUT and change.status.token == tag
    waiting = asyncio.create_task(device.wait_for_change(tag, 2.0))
    await asyncio.sleep(0.05)
    fake20.set_spdif(True, "48 kHz")
    change = await waiting
    assert change.end is WaitEnd.CHANGED and change.status.values["input_format"] == "48 kHz"
    assert change.status.token != tag and change.status.revision == fake20.state["r"]
    fake20.others_held = 2
    assert (await device.wait_for_change(change.status.token, 2.0)).end is WaitEnd.NO_ROOM
    fake20.others_held = 0
    waiting = asyncio.create_task(device.wait_for_change(change.status.token, 2.0))
    for _ in range(200):
        if fake20.held:
            break
        await asyncio.sleep(0.01)
    await fake20.restart(down=0.1)
    assert (await waiting).end is WaitEnd.RESTARTING
    assert fake20.closed_after_end == 1  # the client closed it: the device sends no close
    assert fake20.requests[0] == "/dsp/wait/nonsense" and fake20.requests[1] == f"/dsp/wait/{tag}"


async def test_a_wait_s_errors(fake20: FakePreamp, session) -> None:
    device = DSP_PREAMP.connect(fake20.host, fake20.port, session)
    fake20.wait_missing = True
    with pytest.raises(DeviceNoPushError):
        await device.wait_for_change("x", 1.0)
    fake20.wait_missing = False
    for code in (503, 500):
        fake20.wait_error = code
        with pytest.raises(DeviceBusyError):
            await device.wait_for_change("x", 1.0)
    fake20.wait_error = None
    fake20.wait_bad_reply = True
    with pytest.raises(DeviceBadReplyError):
        await device.wait_for_change("x", 1.0)
    fake20.wait_bad_reply = False
    fake20.wait_hangs = True
    with pytest.raises(DeviceOfflineError):
        await device.wait_for_change(fake20.tag(), 0.5)  # its own time limit
    await asyncio.sleep(0.05)
    assert fake20.waits_closed_by_client == 1


async def test_a_device_that_does_not_take_its_own_tag(fake20: FakePreamp, session) -> None:
    """Answered at once with the very tag sent: every wait would end at once. A bad reply, so the integration polls."""
    fake20.edit_status = lambda out: out.update(w="a/b")
    device = DSP_PREAMP.connect(fake20.host, fake20.port, session)
    with pytest.raises(DeviceBadReplyError, match="own tag"):
        await device.wait_for_change("a/b", 1.0)
    assert fake20.held == 0


# ----------------------------------------------------------------------------- the network player (20.17 on)
@pytest.fixture
async def fake27():
    f = FakePreamp(firmware="20.27")
    await f.start()
    yield f
    await f.stop()


@pytest.fixture
async def client27(fake27: FakePreamp, session: aiohttp.ClientSession) -> DspHttpDevice:
    return DSP_PREAMP.connect(fake27.host, fake27.port, session, timeout=1.0)


async def test_board_1_on_firmware_20_27(client27: DspHttpDevice) -> None:
    """The replies recorded from board 1 on 20.27 (tests/recorded/20.27): the source and the player, nr."""
    state, status = await client27.read_state(), await client27.read_status()
    no_usb = {"usb_format", "usb_recording"}  # no USB yet
    assert set(state.values) | set(status.values) == set(dsp_http.DEFAULT_KEYS) - no_usb
    assert state.values["source"] == 1 and state.part_revision == status.part_revision == 41
    assert dict(state.offered) == {"source": frozenset({0, 1})}  # S/PDIF and Network: no USB part
    assert state.values["player"] == PlayerInfo(
        state="idle",
        controller="lyrion",
        title="When Love Comes To Town",
        artist="B.B. King",
        album="Live At The Apollo",
        duration=292.9,
        position=170.2,
        cover="http://192.0.2.145:9000/music/47a4c547/cover_300x300_o",
        seekable=True,
        play_from_idle=True,
    )
    part = await client27.read_part()
    # The part speaks for the source, the player and the USB part (none on 20.27)
    assert part.part_revision == 41 and part.part == frozenset({"source", "player", "usb_format", "usb_recording"})
    assert part.values == {"source": 1, "player": state.values["player"]}
    assert client27.part_functions == frozenset({"source", "player", "usb_format", "usb_recording"})


async def test_the_part_without_a_player(fake27: FakePreamp, client27: DspHttpDevice) -> None:
    fake27.player_started = False
    state = await client27.read_state()
    assert "source" not in state.values and "player" not in state.values  # src.s alone: no source either
    part = await client27.read_part()
    assert part.values == {} and part.part == frozenset({"source", "player", "usb_format", "usb_recording"})  # all gone
    fake27.edit_state = lambda out: out.pop("src")  # no licence key: no src at all
    assert "source" not in (await client27.read_state()).values


async def test_older_firmware_has_neither(client: DspHttpDevice) -> None:
    state, status = await client.read_state(), await client.read_status()
    assert "source" not in state.values and "player" not in state.values
    assert status.part_revision == 0  # 20.04's status has nr, which never moves without a player
    with pytest.raises(DeviceBadReplyError):
        await client.read_part()  # 404


@pytest.mark.parametrize(
    ("p", "cover"),
    [
        ({"c": "lms", "sv": "192.0.2.145", "hp": 9000, "cv": "a b", "au": ""}, "http://192.0.2.145:9000/music/a%20b/cover_300x300_o"),
        (
            {"c": "lms", "sv": "192.0.2.145", "hp": 9000, "cv": "", "au": "https://example.com/x.png"},
            "http://192.0.2.145:9000/imageproxy/https%3A%2F%2Fexample.com%2Fx.png/image_300x300_o",
        ),
        ({"c": "lms", "sv": "192.0.2.145", "hp": 9002, "cv": "", "au": "/plugins/x.png"}, "http://192.0.2.145:9002/plugins/x.png"),
        ({"c": "lms", "sv": "", "hp": 9000, "cv": "47a4c547", "au": ""}, None),
        ({"c": "dlna", "sv": "192.0.2.145", "cv": "", "au": "http://192.0.2.146:8200/a.jpg"}, "http://192.0.2.146:8200/a.jpg"),
        ({"c": "dlna", "sv": "", "cv": "", "au": "a.jpg"}, None),
        ({"c": "radio", "sv": "192.0.2.145", "hp": 9000, "cv": "x", "au": ""}, None),
    ],
)
def test_the_cover(p: dict, cover: str | None) -> None:
    """Built as the preamp's own page builds it (docs/interface.md, section 10)."""
    assert dsp_http._player({"st": "Playing", **p}).cover == cover


@pytest.mark.parametrize(
    ("st", "state"),
    [("Playing", "playing"), ("Paused", "paused"), ("Buffering", "buffering"), ("Idle", "idle"),
     ("Searching", "searching"), ("Off", "searching"), ("Stopped", None)],
)
def test_the_player_states(st: str, state: str | None) -> None:
    assert dsp_http._player({"st": st}).state == state


def test_radio_and_nobody() -> None:
    radio = dsp_http._player({"st": "Playing", "c": "radio", "d": 0, "e": 12.5, "t": "Artist - Song"})
    assert (radio.controller, radio.duration, radio.seekable, radio.play_from_idle) == ("radio", None, False, False)
    nobody = dsp_http._player({"st": "Idle", "c": "", "sv": "192.0.2.145", "t": ""})
    assert (nobody.controller, nobody.title, nobody.play_from_idle) == (None, None, True)
    assert not dsp_http._player({"st": "Searching", "c": "", "sv": ""}).play_from_idle
    with pytest.raises(DeviceBadReplyError):
        dsp_http._player([1, 2])


@pytest.mark.parametrize(
    ("command", "sent"),
    [
        (Command("player", action="play"), "/dsp/set/np:1"),
        (Command("player", action="pause"), "/dsp/set/np:1"),  # the firmware's toggle: the same command
        (Command("player", action="next"), "/dsp/set/np:2"),
        (Command("player", action="previous"), "/dsp/set/np:3"),
        (Command("player", action="stop"), "/dsp/set/np:5"),
        (Command("player", 83.25, action="seek"), "/dsp/set/seek:83.2"),
        (Command("source", 0), "/dsp/set/src:0"),
        (Command("source", 1), "/dsp/set/src:1"),
    ],
)
async def test_player_and_source_commands(fake27: FakePreamp, client27: DspHttpDevice, command, sent) -> None:
    await client27.send(command)
    assert fake27.requests[-1] == sent


async def test_bad_player_commands(client27: DspHttpDevice) -> None:
    for bad in (
        Command("player", action="volume_up"),
        Command("player", action="toggle"),
        Command("volume", -3.0, action="play"),
        Command("player", float("nan"), action="seek"),
        Command("player", 5),  # a player has actions, no value
    ):
        with pytest.raises(ValueError):
            await client27.send(bad)


async def test_refused_player_commands(fake27: FakePreamp, client27: DspHttpDevice) -> None:
    fake27.player_started = False
    with pytest.raises(DeviceRefusedError) as err:
        await client27.send(Command("player", action="play"))
    assert (err.value.status, err.value.reason) == (400, "bad")
    fake27.player_started = True
    await client27.send(Command("shutdown", True))
    with pytest.raises(DeviceRefusedError) as err:
        await client27.send(Command("player", action="next"))
    assert err.value.shut_down
