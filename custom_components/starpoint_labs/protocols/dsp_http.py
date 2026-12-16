"""The ``dsp-http`` protocol: the HTTP interface of the DSP Preamp (firmware 20.xx). No Home Assistant in it.

The only module that knows the ``/dsp/`` addresses and the keys of their replies. It implements the device
interface (``device.py``): where each function (``functions.py``) is read and how it is sent. The default keys
are the DSP Preamp's; another model on dsp-http gives its own keys for the functions it has them for, as data
(``DspHttp(keys=...)``). See docs/interface.md for every key and command used here.

- status: ``GET /dsp/poll/9``, 80 bytes: the change counter ``r``, power state and the S/PDIF status. Page 9
  makes the firmware read no meters and take nothing from an open web page.
- state: ``GET /dsp/state``, the full state (about 3.5 to 7 KB). Asked for only when ``r`` changed.
- commands: ``GET /dsp/set/<key>:<value>[,<key>:<value>...]``.
- push (firmware 20.08 on, when the state has ``ws``): ``GET /dsp/wait/<tag>``, held by the device until its
  status's tag ``w`` is no longer the one sent, or ``ws`` seconds pass (docs/interface.md, section 9).
- the network player (firmware 20.17 on, ``src.p`` in the state): ``GET /dsp/np``, the source and the player alone
  (about 300 bytes), read only when the player's revision ``nr`` in a status moved (docs/interface.md, section 10).

The device answers one request at a time, except a held one; so does this module, per device: the requests above
one after another, and beside them at most one wait, on a connection of its own that this module closes after
the answer.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import aiohttp

from ..device import (
    BUFFERING,
    DROPPED_LIVE_STREAM,
    DROPPED_NO_SERVER,
    DROPPED_NO_STATION,
    IDLE,
    LYRION,
    PAUSED,
    PLAYING,
    RADIO,
    SEARCHING,
    UPNP,
    Command,
    DeviceBadReplyError,
    DeviceBusyError,
    DeviceChange,
    DeviceDroppedError,
    DeviceIdentity,
    DeviceNoPushError,
    DeviceOfflineError,
    DeviceReading,
    DeviceRefusedError,
    DeviceUnsupportedError,
    PlayerInfo,
    StateInfo,
    WaitEnd,
)
from ..functions import PLAYER_ACTIONS, check_function_ids

NAME = "dsp-http"
# The newest version of the /dsp/ interface ("api" in the state) this module knows. A device reporting a newer
# one is refused with "update the integration". "api" changes only when a key or command is removed or changes
# its meaning; adding a key does not change it.
API = 1
STATUS_PAGE = 9  # a page number the web page never uses: no meters, no clip bits (docs/interface.md, section 2)
DEFAULT_PORT = 80
DEFAULT_TIMEOUT = 5.0  # s; the device answers in milliseconds when it answers at all

# The device ID is the Ethernet MAC (and the licence's subject); "lic" holds it again.
PRIVATE_KEYS = frozenset({"id", "lic"})
# Learned remote codes ("ir.k"): the codes of the owner's remote. Diagnostics give only how many.
COUNTED_KEYS = frozenset({"ir.k"})
# The network player's server address and artwork address: on the owner's network. Diagnostics hide them.
PRIVATE_PATHS = frozenset({"src.p.sv", "src.p.au"})
PART_PATH = "/dsp/np"  # the player's part alone (20.17 on)
# The device ID's form: 12 hex digits (docs/interface.md, section 4); an entry's unique ID is stored lowercased.
DEVICE_ID = re.compile(r"[0-9A-Fa-f]{12}")


def _product(raw: Mapping[str, Any]) -> str | None:
    """The product's own name ("DSP Preamp"), reported from firmware 20.06 (seen on 20.08)."""
    product = raw.get("product")
    return product.strip() if isinstance(product, str) and product.strip() else None


# A device that answers /dsp/state with these and reports no "model" is a DSP Preamp: firmware before 20.06
# reports none (recorded on 20.04); from 20.06 it reports "model" and "api" (recorded on 20.08).
_DSP_PREAMP_KEYS = ("og", "md", "mv", "fr")
_DSP_PREAMP_MODEL = "dsp-preamp"


@dataclass(frozen=True)
class Key:
    """Where one function is in the replies, and how it is sent.

    ``path``: dotted, in the state (or the status, ``status=True``); a list there for a numbered function.
    ``command``: a format with ``{value}`` (a switch's 0 or 1, a number, a select's index from 0), ``{option}``
    (a select's option from 1) and ``{n}`` (a numbered function's item from 1); None for a reading.
    ``options``: a list beside it whose length is a select's number of options.
    ``values``: a select with fixed options: the device's value for each option, in the options' order (the model
    gives the options); None: the option's index is the device's value. ``offered_with``: a device value of
    ``values`` that is offered only when this path is in the same reply (the source the firmware has).
    ``names``: a list the value indexes; the function's value is the item (None when the index is not in it).
    ``requires``: a path that must be in the same reply for the function to have a value.
    ``reason``: a sensor with fixed states: the path of the device's text beside it, why it is in its state (read
    where the reply has it); the value is a ``StateInfo``, its state the index by ``values``.
    ``part``: also in the part's own reply (``/dsp/np``), which is read when its revision ``nr`` moves.
    ``player``: the value is a player's object, read as ``_player`` reads it; ``actions`` its commands, per action
    of ``functions.PLAYER_ACTIONS`` (``{value}``: the action's value). Two actions with one command are a toggle.
    ``plain_actions``: commands for play and pause that each do only what they say, there where the player's object
    has ``plain_key`` at 1 (the device says so); a command sent as plain (``Command.plain``) takes them.
    """

    path: str
    status: bool = False
    command: str | None = None
    options: str | None = None
    values: tuple[int, ...] | None = None
    offered_with: Mapping[int, str] | None = None
    names: str | None = None
    requires: str | None = None
    reason: str | None = None
    part: bool = False
    player: bool = False
    actions: Mapping[str, str] | None = None
    plain_key: str | None = None
    plain_actions: Mapping[str, str] | None = None


# The DSP Preamp's keys (docs/interface.md, section 1): the defaults for every model on dsp-http.
DEFAULT_KEYS: dict[str, Key] = {
    "volume": Key("mv", command="master:{value:.2f}"),
    "mute": Key("mu", command="mute:{value}"),
    "standby": Key("sb", status=True, command="standby:{value}"),
    "shutdown": Key("sd", status=True, command="shutdown:{value}"),
    "preset": Key("a", command="preset:{value}"),
    "group_trim": Key("og.t", command="o{n}.t:{value:.1f}"),
    "group_mute": Key("og.m", command="o{n}.m:{value}"),
    "group_name": Key("og.n"),
    "mode": Key("md.a", options="md.n", command="md.r:{option}"),
    "mode_name": Key("md.a", names="md.n"),
    "input_signal": Key("k", status=True),
    "input_format": Key("s", status=True),
    # 20.17 on (docs/interface.md, section 10). The source only with the player: 20.16 and older report src.s with
    # no player behind "Network". The sources by src.s: 0, 1, and 3 (USB, 20.37 on) only where the state reports the
    # USB part src.u. 2 is the firmware's step, never a source. np:1 is the firmware's play/pause toggle; np:6 play
    # and np:7 pause do only what they say (20.28 on), and src.p.pp says so (20.34 on): used only where it does.
    "source": Key(
        "src.s", command="src:{value}", requires="src.p", part=True, values=(0, 1, 3), offered_with={3: "src.u"}
    ),
    # 20.37 on: the USB input's rate line, as S/PDIF's (input_format) is shown. In the state and /dsp/np only. From
    # 20.76 a change of the USB part raises nr (one a second at most), so /dsp/np brings it; 20.37 to 20.75 move
    # neither r nor nr for it, so it is as fresh as the last state or part read (docs/interface.md, section 10).
    "usb_format": Key("src.u.n", part=True),
    # 20.82 on: what the computer records over USB, src.u.i 0 (nothing), 1 (the preamp's output), 2 (exact silence),
    # and while 2 why, src.u.iw (the firmware's words, with a rate in some). A change raises nr as the rest of the USB
    # part does, so /dsp/np brings it. Another value (a later firmware's) is unknown (docs/interface.md, section 10).
    "usb_recording": Key("src.u.i", part=True, values=(0, 1, 2), reason="src.u.iw"),
    "player": Key(
        "src.p",
        part=True,
        player=True,
        actions={
            "play": "np:1",
            "pause": "np:1",
            "next": "np:2",
            "previous": "np:3",
            "stop": "np:5",
            "seek": "seek:{value:.1f}",
        },
        plain_key="pp",
        plain_actions={"play": "np:6", "pause": "np:7"},
    ),
}

# The player's states as the firmware names them ("p.st"). Off and Searching: started, nothing to play from yet.
_PLAYER_STATES = {
    "Playing": PLAYING,
    "Paused": PAUSED,
    "Buffering": BUFFERING,
    "Idle": IDLE,
    "Searching": SEARCHING,
    "Off": SEARCHING,
}
_CONTROLLERS = {"lms": LYRION, "dlna": UPNP, "radio": RADIO}
# 20.34 on: why a transport command (np, seek) was dropped, "why" beside "ok":0 in the answer: every reason the
# firmware has (docs/interface.md, section 10). Another is shown in the firmware's own words.
_DROPPED = {
    "no Lyrion server": DROPPED_NO_SERVER,
    "no station on": DROPPED_NO_STATION,
    "a live stream": DROPPED_LIVE_STREAM,
}
# The size asked of Lyrion, which scales the cover itself (owner, 2026-12-11: 300 px for Home Assistant's cards; the
# preamp's own page asks 150). Only Lyrion's covers: a UPnP server's albumArtURI is taken as it is, the radio has none.
COVER_SIZE = "300x300"
_IPV4 = re.compile(r"(?:\d{1,3}\.){3}\d{1,3}")


def _text(v: Any) -> str | None:
    return v if isinstance(v, str) and v else None


def _seconds(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        return None
    return float(v)


def _cover(p: Mapping[str, Any], controller: str | None) -> str | None:
    """The cover's address, built as the preamp's own page builds it (docs/interface.md, section 10)."""
    au = _text(p.get("au")) or ""
    web = au.startswith(("http://", "https://"))
    if controller == UPNP:
        return au if web else None  # the media server's albumArtURI as it is
    if controller == RADIO:
        return None  # stations send no artwork
    sv, hp = _text(p.get("sv")), p.get("hp")
    if sv is None or _IPV4.fullmatch(sv) is None:
        return None
    port = hp if isinstance(hp, int) and not isinstance(hp, bool) and 0 < hp < 65536 else 9000
    base = f"http://{sv}:{port}"
    if au:
        if web:
            return f"{base}/imageproxy/{quote(au, safe='')}/image_{COVER_SIZE}_o"
        return f"{base}/{au.lstrip('/')}"
    cv = _text(p.get("cv"))
    return f"{base}/music/{quote(cv, safe='')}/cover_{COVER_SIZE}_o" if cv else None


def _player(p: Any, key: Key | None = None) -> PlayerInfo:
    """``src.p``, the network player (firmware 20.17 on), in the integration's terms. ``key``: the player's key
    (default: the DSP Preamp's), for its plain play and pause."""
    key = key if key is not None else DEFAULT_KEYS["player"]
    if not isinstance(p, Mapping):
        raise DeviceBadReplyError("the player's part is not an object")
    controller = _CONTROLLERS.get(p.get("c"))  # type: ignore[arg-type]
    duration = _seconds(p.get("d"))
    duration = duration if duration else None  # 0: unknown (radio)
    # Play from Idle: Lyrion plays its playlist, a UPnP app's track plays again. Nobody yet (c empty): commands go to
    # Lyrion, which takes them only while a server is connected. The radio keeps a play sent with no station on.
    from_idle = controller in (LYRION, UPNP) or (controller is None and _text(p.get("sv")) is not None)
    return PlayerInfo(
        state=_PLAYER_STATES.get(p.get("st")),  # type: ignore[arg-type]
        controller=controller,
        title=_text(p.get("t")),
        artist=_text(p.get("ar")),
        album=_text(p.get("al")),
        duration=duration,
        position=_seconds(p.get("e")),
        cover=_cover(p, controller),
        seekable=controller in (LYRION, UPNP) and duration is not None,
        play_from_idle=from_idle,
        plain_play_pause=bool(key.plain_key and key.plain_actions) and p.get(key.plain_key or "") == 1,
    )


def _part_revision(raw: Mapping[str, Any]) -> int | None:
    """``nr``: the network player's revision (in the status, the state and /dsp/np)."""
    nr = raw.get("nr")
    return nr if isinstance(nr, int) and not isinstance(nr, bool) else None


_MISSING = object()


def _at(raw: Mapping[str, Any], path: str) -> Any:
    v: Any = raw
    for part in path.split("."):
        if not isinstance(v, Mapping) or part not in v:
            return _MISSING
        v = v[part]
    return v


def encode_name(text: str) -> str:
    """A name as the preamp takes it in a command: hex of its printable ASCII characters (0x20 to 0x7E).

    The web page does the same (cleanName, then hex); the preamp keeps 10 characters of a group name and 8 of a
    mode name. No function sends names yet.
    """
    return "".join(f"{ord(c):02x}" for c in text if 0x20 <= ord(c) <= 0x7E)


class _Http:
    """Requests to one device, one at a time, never overlapping."""

    def __init__(
        self,
        host: str,
        session: aiohttp.ClientSession,
        *,
        port: int = DEFAULT_PORT,
        timeout: float = DEFAULT_TIMEOUT,
        password: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        # CONFIRM: the preamp has no password today (as v13.40). When the firmware gets one, how it is sent
        # is decided there; _auth() is the one place that adds it to a request.
        self._password = password
        self._lock = asyncio.Lock()

    @property
    def base_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        return f"http://{host}" if self.port == DEFAULT_PORT else f"http://{host}:{self.port}"

    def _auth(self) -> dict[str, str]:
        """Headers for a password. None today."""
        return {}

    async def _fetch(self, path: str, limits: aiohttp.ClientTimeout, close: bool = False) -> tuple[int, str]:
        """One GET: its status and text. ``close``: on a connection that is closed after the answer."""
        url = self.base_url + path
        headers = {**self._auth(), **({"Connection": "close"} if close else {})}
        for attempt in (1, 2):
            try:
                async with self._session.get(url, timeout=limits, headers=headers) as resp:
                    return resp.status, await resp.text(errors="replace")
            except TimeoutError as err:
                raise DeviceOfflineError(f"{self.host}: no answer within {limits.total:g} s") from err
            except aiohttp.ClientConnectorError as err:  # a new connection failed: nobody there
                raise DeviceOfflineError(f"{self.host}: {err.__class__.__name__}: {err}") from err
            except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError) as err:
                # The device's server closes an idle kept-alive connection when it needs the socket for
                # another client: the pooled connection was stale. Once more on a new one. Every command
                # sets an absolute value, and a wait changes nothing, so a repeat is harmless.
                if attempt == 2:
                    raise DeviceOfflineError(f"{self.host}: {err.__class__.__name__}: {err}") from err
            except aiohttp.ClientError as err:
                raise DeviceOfflineError(f"{self.host}: {err.__class__.__name__}: {err}") from err
            except OSError as err:
                raise DeviceOfflineError(f"{self.host}: {err}") from err
        raise AssertionError("unreachable")

    async def _get(self, path: str) -> dict[str, Any]:
        async with self._lock:
            status, text = await self._fetch(path, self._timeout)
        body = self._parse(text)
        if status == 200:
            if body is None:
                raise DeviceBadReplyError(f"{self.host}{path}: the reply is not JSON")
            return body
        err = body.get("err") if body is not None else None
        if status in (429, 503) or err == "svcwait":
            raise DeviceBusyError(f"{self.host}: busy ({status} {err or ''})".rstrip())
        if isinstance(err, str) and (status in (400, 403, 409) or err == "svc"):
            # Firmware 20.05 and older send 403 and 429 with the status line "500" (docs/interface.md, 5)
            raise DeviceRefusedError(status, err, f"{self.host}: refused ({status} {err})")
        raise DeviceBadReplyError(f"{self.host}{path}: HTTP {status}")

    @staticmethod
    def _parse(text: str) -> dict[str, Any] | None:
        try:
            body = json.loads(text)
        except ValueError:
            return None
        return body if isinstance(body, dict) else None


def _token(raw: Mapping[str, Any]) -> str | None:
    """The status's tag ``w`` (firmware 20.08 on): opaque, compared whole."""
    w = raw.get("w")
    return w if isinstance(w, str) and w else None


def _hold(raw: Mapping[str, Any]) -> float | None:
    """``ws``: the longest time the device holds a wait, in seconds. None: no waiting (firmware 20.07 and older)."""
    ws = raw.get("ws")
    if isinstance(ws, bool) or not isinstance(ws, (int, float)) or not 0 < ws <= 3600:
        return None
    return float(ws)


def _api(raw: Mapping[str, Any], host: str) -> int | None:
    api = raw.get("api")
    if api is None:
        return None
    if isinstance(api, bool) or not isinstance(api, int):
        raise DeviceBadReplyError(f"{host}: the state's api is not a number")
    return api


class DspHttpDevice(_Http):
    """One device that speaks dsp-http, read and commanded through its model's keys."""

    private_keys = PRIVATE_KEYS
    counted_keys = COUNTED_KEYS
    private_paths = PRIVATE_PATHS

    def __init__(self, host: str, session: aiohttp.ClientSession, *, keys: Mapping[str, Key], **kwargs: Any) -> None:
        super().__init__(host, session, **kwargs)
        self._keys = keys
        self.part_functions = frozenset(f for f, k in keys.items() if k.part)

    def _reading(self, raw: dict[str, Any], status: bool, part: bool = False) -> DeviceReading:
        values: dict[str, Any] = {}
        options: dict[str, int] = {}
        offered: dict[str, frozenset[int]] = {}
        for function, key in self._keys.items():
            if (not key.part) if part else key.status != status:
                continue
            value = _at(raw, key.path)
            if value is _MISSING or (key.requires is not None and _at(raw, key.requires) is _MISSING):
                continue
            if key.player:
                try:
                    value = _player(value, key)
                except DeviceBadReplyError as err:
                    raise DeviceBadReplyError(f"{self.host}: {err}") from err
            if key.options is not None:
                listed = _at(raw, key.options)
                if not isinstance(listed, list) or not listed:
                    continue
                options[function] = len(listed)
            if key.values is not None:
                # The device's value as the option's index; a value that is no option: none (unknown)
                ok = isinstance(value, int) and not isinstance(value, bool) and value in key.values
                value = key.values.index(value) if ok else None
                if key.offered_with:
                    offered[function] = frozenset(
                        i
                        for i, v in enumerate(key.values)
                        if v not in key.offered_with or _at(raw, key.offered_with[v]) is not _MISSING
                    )
            if key.names is not None:
                names = _at(raw, key.names)
                if not isinstance(names, list):
                    continue
                ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(names)
                value = names[value] if ok else None
            if key.reason is not None:
                value = StateInfo(value, _text(_at(raw, key.reason)))
            values[function] = value
        if part:
            nr = _part_revision(raw)
            if nr is None:
                raise DeviceBadReplyError(f"{self.host}: the player's reply has no revision")
            return DeviceReading(
                revision=-1, values=values, offered=offered, part_revision=nr, part=self.part_functions, raw=raw
            )
        try:
            revision = int(raw["r"])
        except (KeyError, TypeError, ValueError) as err:
            raise DeviceBadReplyError(f"{self.host}: the reply has no revision ({err})") from err
        return DeviceReading(
            revision=revision,
            values=values,
            options=options,
            offered=offered,
            token=_token(raw),
            part_revision=_part_revision(raw),
            raw=raw,
        )

    async def read_status(self) -> DeviceReading:
        """The cheap request: ``/dsp/poll/9``."""
        return self._reading(await self._get(f"/dsp/poll/{STATUS_PAGE}"), status=True)

    async def read_state(self) -> DeviceReading:
        """The full state: ``/dsp/state``."""
        raw = await self._get("/dsp/state")
        api = _api(raw, self.host)
        model = str(raw["model"]) if "model" in raw else None
        if api is not None and api > API:
            raise DeviceUnsupportedError(
                _product(raw) or model or _DSP_PREAMP_MODEL,
                f"{self.host}: interface version {api}, this integration knows {API}",
                api=api,
                known=API,
            )
        if "fr" not in raw:
            raise DeviceBadReplyError(f"{self.host}: the state has no firmware version")
        reading = self._reading(raw, status=False)
        return DeviceReading(
            revision=reading.revision,
            values=reading.values,
            options=reading.options,
            offered=reading.offered,
            firmware=str(raw["fr"]),
            device_id=str(raw.get("id", "")),
            model=model,
            product=_product(raw),
            api=api,
            token=reading.token,
            hold=_hold(raw) if reading.token is not None else None,
            part_revision=reading.part_revision,
            raw=raw,
        )

    async def read_part(self) -> DeviceReading:
        """The network player's part alone: ``/dsp/np`` (``revision`` is -1: the reply has no ``r``)."""
        return self._reading(await self._get(PART_PATH), status=False, part=True)

    def _command(self, command: Command) -> str:
        key = self._keys.get(command.function)
        if command.action is not None:
            actions = key.actions if key is not None else None
            if command.action not in PLAYER_ACTIONS or not actions or command.action not in actions:
                raise ValueError(f"{command.function}: no action {command.action!r}")
            if command.plain:  # never the toggle in its place
                actions = key.plain_actions if key is not None else None
                if not actions or command.action not in actions:
                    raise ValueError(f"{command.function}: no plain {command.action!r}")
            v = command.value
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ValueError(f"{command.function}: {v!r}")
            return actions[command.action].format(value=v)
        if key is None or key.command is None:
            raise ValueError(f"no command for {command.function!r}")
        numbered = "{n}" in key.command
        n = command.index
        if numbered != (n is not None) or (n is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 1)):
            raise ValueError(f"{command.function}: item {n!r}")
        v = command.value
        if isinstance(v, bool):
            v = int(v)
        elif isinstance(v, float) and not math.isfinite(v):
            raise ValueError(f"{command.function}: not a number")
        elif not isinstance(v, (int, float)):
            raise ValueError(f"{command.function}: {v!r}")
        if "{option}" in key.command and (not isinstance(v, int) or v < 0):
            raise ValueError(f"{command.function}: option {v!r}")
        if key.values is not None:  # the option's index as the device's value
            if not isinstance(v, int) or not 0 <= v < len(key.values):
                raise ValueError(f"{command.function}: option {v!r}")
            v = key.values[v]
        return key.command.format(value=v, option=int(v) + 1, n=n)

    async def send(self, *commands: Command) -> int:
        """``/dsp/set/<commands>``. Every command is checked before anything is sent. A transport command the player
        drops (20.34 on: ``"ok":0`` and ``"why"`` in the answer, HTTP 200) raises DeviceDroppedError; ``"ok":1``, and
        an answer without ``ok`` (older firmware, or no transport command), are a success."""
        if not commands:
            raise ValueError("no command")
        cmd = ",".join(self._command(c) for c in commands)
        raw = await self._get(f"/dsp/set/{cmd}")
        ok = raw.get("ok")
        if ok == 0 and not isinstance(ok, bool):
            why = raw.get("why")
            reason = why.strip() if isinstance(why, str) else ""
            raise DeviceDroppedError(reason, _DROPPED.get(reason), f"{self.host}: dropped ({reason or 'no reason'})")
        try:
            return int(raw["r"])
        except (KeyError, TypeError, ValueError) as err:
            raise DeviceBadReplyError(f"{self.host}: the command's reply lacks {err}") from err

    async def wait_for_change(self, token: str, limit: float) -> DeviceChange:
        """``/dsp/wait/<tag>``: beside the other requests (not one after them), on a connection closed after the
        answer (``Connection: close``), so no waiting connection outlives its wait: after ``wa`` 4 the device
        restarts without closing it, and a cancelled wait closes it too."""
        path = "/dsp/wait/" + quote(token, safe="-._~")
        status, text = await self._fetch(path, aiohttp.ClientTimeout(total=limit), close=True)
        body = self._parse(text)
        if status == 404:
            raise DeviceNoPushError(f"{self.host}: no /dsp/wait (firmware before 20.08, or not ready)")
        if status in (500, 503):  # no memory for the reply; the core has not started
            err = body.get("err") if body is not None else None
            raise DeviceBusyError(f"{self.host}: busy ({status} {err or ''})".rstrip())
        if status != 200 or body is None:
            raise DeviceBadReplyError(f"{self.host}{path}: HTTP {status}")
        wa = body.get("wa")
        reading = self._reading(body, status=True)
        if isinstance(wa, bool) or wa not in tuple(WaitEnd) or reading.token is None:
            raise DeviceBadReplyError(f"{self.host}: the wait's reply has no tag or no ending ({wa!r})")
        end = WaitEnd(wa)
        if end is WaitEnd.NOW and reading.token == token:
            # The device did not take the tag as sent: every wait would end at once.
            raise DeviceBadReplyError(f"{self.host}: the device does not recognise its own tag {token!r}")
        return DeviceChange(status=reading, end=end)


class DspHttp:
    """The dsp-http protocol with one model's keys: the default keys, with the model's own where it has them."""

    name = NAME

    def __init__(self, keys: Mapping[str, Key] | None = None) -> None:
        check_function_ids(keys or {}, NAME)
        self.keys: dict[str, Key] = {**DEFAULT_KEYS, **(keys or {})}

    def connect(self, host: str, port: int, session: aiohttp.ClientSession, **kwargs: Any) -> DspHttpDevice:
        return DspHttpDevice(host, session, keys=self.keys, port=port, **kwargs)

    @staticmethod
    def is_device_id(text: str) -> bool:
        return DEVICE_ID.fullmatch(text) is not None


async def identify(host: str, port: int, session: aiohttp.ClientSession) -> DeviceIdentity:
    """What the device at this address is: one ``/dsp/state``.

    From firmware 20.06 the state carries ``model`` and ``api``. A device without ``model`` that answers with the
    DSP Preamp's keys is a DSP Preamp (firmware before 20.06, see ``_DSP_PREAMP_KEYS``). Anything else is not a
    device this protocol knows: DeviceBadReplyError.
    """
    raw = await _Http(host, session, port=port)._get("/dsp/state")
    if "model" in raw:
        if not isinstance(raw["model"], str) or not raw["model"]:
            raise DeviceBadReplyError(f"{host}: the state's model is not a name")
        model, reported = raw["model"], True
    elif all(k in raw for k in _DSP_PREAMP_KEYS):
        model, reported = _DSP_PREAMP_MODEL, False
    else:
        raise DeviceBadReplyError(f"{host}: the state names no model and is not a DSP Preamp's")
    return DeviceIdentity(
        model=model,
        product=_product(raw),
        reported=reported,
        api=_api(raw, host),
        device_id=str(raw.get("id", "")),
        firmware=str(raw.get("fr", "")),
    )
