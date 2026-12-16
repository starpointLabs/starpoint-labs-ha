"""A fake DSP Preamp: answers /dsp/state, /dsp/poll/<page> and /dsp/set/<commands> as firmware 20.04 does
(the default), as 20.08 does (``firmware="20.08"``: push), as 20.27 does (``firmware="20.27"``: push and the
network player, ``/dsp/np``, play and pause one toggle), as 20.71 does (``firmware="20.71"``: also USB as the
third source, the USB part ``src.u``, plain play ``np:6`` and pause ``np:7`` announced by ``src.p.pp``, and a
transport command that cannot be carried out now dropped, with ``ok`` and ``why`` in the answer), as 20.81 does
(``firmware="20.81"``: also ``src.usbfs``, and a change of the USB part raising ``nr``, one a second at most) or as
21.07 does (``firmware="21.07"``: also recording over USB, 20.82 on: ``src.u.i`` and ``src.u.iw``, announced as the
rest of the USB part), for the keys the integration uses.

Built from the replies recorded from board 1 (tests/recorded/20.04/, 20.08/, 20.27/, 20.71/, 20.81/ and 21.07/) and
from the
firmware's behaviour as docs/interface.md describes it (section 10 for the player and USB). It keeps state, so a
command changes what the next state shows, and it can be slow, answer 503, send a bad reply, drop the connection (a
restart) or stop listening.

Run on its own, to point a real Home Assistant at it:

    .venv\\Scripts\\python tests\\fake_preamp.py --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import copy
import json
import math
import random
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aiohttp import web

RECORDED = Path(__file__).parent / "recorded"
FIRMWARES = ("20.04", "20.08", "20.27", "20.71", "20.81", "21.07")  # the recordings there

# The reasons the firmware tests before standby (it shows the first that applies)
_BEFORE_STANDBY = ("a restart", "full speed: 48000 Hz at most")

MV_MIN = -80.0  # the lowest master volume
OG_MIN, OG_MAX = -20.0, 6.0  # a group trim's range
NOG = 4
NMODE = 4

# Modes the fake can be put in
OK = "ok"
CORE_NOT_STARTED = "core_not_started"  # 503 {"err":"core not started"}
BAD_REPLY = "bad_reply"  # 200 with something that is not the preamp's JSON
DROP = "drop"  # the connection is closed without a reply (the preamp restarting)
HANG = "hang"  # no reply until the client gives up


def load_recorded(name: str, firmware: str = "20.04") -> dict[str, Any]:
    """A reply recorded from board 1 with this firmware, parsed."""
    return json.loads((RECORDED / firmware / name).read_text(encoding="utf-8"))


def _strtof(val: str) -> float:
    """C's strtof, as the preamp reads a value: the longest number at the start, else 0."""
    m = re.match(r"\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", val)
    return float(m.group(0)) if m else 0.0


def _atoi(val: str) -> int:
    """C's atoi: the digits at the start, else 0."""
    m = re.match(r"\s*[+-]?\d+", val)
    return int(m.group(0)) if m else 0


def _round01(v: float) -> float:
    """roundf(v * 10) / 10, as the firmware stores levels (rounds halves away from zero)."""
    return math.copysign(math.floor(abs(v) * 10.0 + 0.5), v) / 10.0


class FakePreamp:
    """The preamp's state and its three requests."""

    def __init__(
        self,
        state: dict[str, Any] | None = None,
        poll: dict[str, Any] | None = None,
        *,
        report_model: bool = False,
        product: str | None = None,
        firmware: str = "20.04",
    ) -> None:
        if firmware not in FIRMWARES:
            raise ValueError(f"no recording of firmware {firmware}")
        base = copy.deepcopy(state if state is not None else load_recorded("state.json", firmware))
        if report_model:
            # From firmware 20.06 the state names the model and the interface's version beside "fr", as the
            # 20.08 recording shows. Here added to an older reply.
            base["model"], base["api"] = "dsp-preamp", 1
        if product is not None:
            base["product"] = product  # from 20.06: the product's own name (the 20.08 recording has it)
        self.state: dict[str, Any] = base
        self.state.setdefault("nr", 0)
        # The network player (20.17 on): src.p in the state, /dsp/np, the commands np and seek. Older firmware has
        # src.s and src.n but no player, and answers /dsp/np with 404.
        src = base.get("src")
        self.has_player = isinstance(src, dict) and isinstance(src.get("p"), dict)
        self.player_started = self.has_player  # False: the player has not started (no p, np and seek refused)
        # 20.34 on: np:6 / np:7 (20.28 on) announced by "pp"; a transport command that cannot be carried out now
        # dropped, the answer saying so. 20.37 on (the 20.71 recording): USB, src:3 and the USB part. Older: none.
        newer = float(firmware) >= 20.34
        usb = float(firmware) >= 20.37
        self.has_usb = usb  # src:3 taken, src:2 steps through USB
        # 20.76 on: a change of what src.u shows raises nr, one a second at most; the latest state always announced
        # (a change inside the second after a raise is announced when the second is over, if it still stands)
        self.usb_moves_nr = float(firmware) >= 20.76
        # 20.82 on: src.u.i, what the computer records (0 nothing, 1 the preamp's output, 2 exact silence), and
        # src.u.iw, why silence, only while i is 2. Set with set_usb(i=..., iw=...); standby is derived (below)
        self.usb_records = float(firmware) >= 20.82
        self.usb_gap_s = 1.0  # the firmware's second; tests make it shorter
        self.usb_raises = 0  # nr raised for the USB part
        self.usb_held_back = 0  # changes made inside the second after a raise (each run counted once)
        self._usb_shown: tuple[Any, ...] | None = None
        self._usb_raised_at = -math.inf
        self._usb_timer: asyncio.TimerHandle | None = None
        self._usb_started = usb and isinstance(src, dict) and isinstance(src.get("u"), dict)  # src.u reported
        self._usb_shown = self._usb_sig()  # the first state is in every first read: nothing to announce
        self.plain_keys = newer  # np:6 and np:7 taken
        self.drops = newer  # a command that cannot be carried out now: dropped, {"ok":0,"why":...}
        self._np_result: tuple[int, str] | None = None  # this request's np / seek: (1, "") taken, (0, why) dropped
        self._e_at = time.monotonic()  # when "e" was last set: while playing it runs on, as the player counts it
        self.player_delay = 0.0  # seconds before a transport command shows (Lyrion takes ~0.4 s)
        self.pending_radio_toggle = False  # np:1 on the radio with no station on: kept, toggles the next start
        album = {"ar": "B.B. King", "al": "Live At The Apollo", "cv": "47a4c547"}
        self.playlist: list[dict[str, Any]] = [
            {"t": "When Love Comes To Town", "d": 292.9, **album},
            {"t": "Sweet Sixteen", "d": 645.1, **album},
            {"t": "The Thrill Is Gone", "d": 327.0, **album},
        ]
        self.track = 0
        self.stations = ["Station One", "Station Two", "Station Three"]
        self.transport: list[str] = []  # what each transport command did, in order ("pause", "play", "next", ...)
        # Firmware 20.08 on: "w" (the status's tag) in the state and the status, "ws" in the state
        self.push = "ws" in base
        self.hold_s: float = base.get("ws", 25)  # the longest hold, s ("ws"); tests make it short
        self.start_id = "5e1f0a03"  # the first part of the tag; a new one at each restart (come_back)
        self._tag_seq = 0
        self._tag_status: str | None = None
        # /dsp/wait (20.08 on, with push): every ending can be made
        self.max_held = 2  # the preamp holds two waits in all, for every client
        self.others_held = 0  # held by other clients: a wait beyond max_held is answered at once, "wa":3
        self.wait_error: int | None = None  # 500 or 503 for /dsp/wait only
        self.wait_bad_reply = False  # /dsp/wait answers 200 with JSON that is not a wait's reply
        self.wait_missing = False  # /dsp/wait answers 404, as firmware 20.07 and older (whatever the state says)
        self.wait_hangs = False  # a held wait is never answered: the client's own time limit ends it
        self.restarting = False  # held waits (and new ones) are answered "wa":4, Connection: close, no close sent
        self.held = 0  # waits held now
        self.max_held_seen = 0
        self._held: list[web.Request] = []  # the held waits' requests, to see at once which the client closed
        self.wait_answers: list[int] = []  # every "wa" sent, in order
        self.waits_closed_by_client = 0  # a held wait whose connection the client closed before an answer
        self.closed_after_end = 0  # connections the client closed itself after a "wa":4
        self._closing = False  # go_away(): held waits end with no reply
        poll = poll if poll is not None else load_recorded("poll_9.json", firmware)
        self.spdif_locked: int = int(poll.get("k", 0))
        self.spdif_text: str = str(poll.get("s", "No signal"))
        # The two presets: master, mute, output groups and modes belong to each (og_[which], presets_[which])
        self.presets: list[dict[str, Any]] = [self._preset_part(base), self._preset_part(base)]
        self.mode = OK
        self.delay = 0.0  # seconds before each reply
        self.power_delay = 0.0  # seconds before a standby / shutdown request takes effect (the main loop)
        self.refuse_all_sets = False  # every /dsp/set answers 400 {"err":"bad"}
        self.drop_next = 0  # this many requests are dropped (a kept-alive connection the server closed)
        self.requests: list[str] = []  # every path asked for, in order
        # Change each state or status reply before it is sent: another model, or one that lacks something
        self.edit_state: Callable[[dict[str, Any]], None] | None = None
        self.edit_status: Callable[[dict[str, Any]], None] | None = None
        self.in_flight = 0
        self.max_in_flight = 0
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self.host = "127.0.0.1"
        self.port = 0
        self._tasks: set[asyncio.Task] = set()
        self._release = asyncio.Event()  # set by stop(): a hanging request ends

    # ------------------------------------------------------------------ state
    @staticmethod
    def _preset_part(s: dict[str, Any]) -> dict[str, Any]:
        return {"mv": s["mv"], "mu": s["mu"], "og": copy.deepcopy(s["og"]), "md": copy.deepcopy(s["md"])}

    @property
    def active(self) -> dict[str, Any]:
        return self.presets[self.state["a"]]

    def _touch(self) -> None:
        self.state["r"] = (self.state["r"] + 1) & 0xFFFFFFFF

    def state_json(self) -> dict[str, Any]:
        tag = self.tag()  # taken before the state is built, as the preamp does
        out = copy.deepcopy(self.state)
        out.update(copy.deepcopy(self.active))
        if "src" in out:
            out["src"] = self.src_reply()
            if out["src"] is None:
                del out["src"]
        out.pop("w", None)
        out.pop("ws", None)
        if self.push:
            out["w"], out["ws"] = tag, self.hold_s
        if self.edit_state is not None:
            self.edit_state(out)
        return out

    def _status_part(self) -> dict[str, Any]:
        """The status keys of a page-9 reply: everything before the meters. The tag follows these."""
        s = self.state
        return {
            "r": s["r"],
            "nr": s["nr"],
            "rs": s["rs"],
            "sb": s["sb"],
            "sd": s["sd"],
            "k": self.spdif_locked,
            "s": self.spdif_text,
        }

    def tag(self) -> str:
        """The status's tag: ``<start id>-<count>``; the count goes up when the status part changes."""
        now = json.dumps(self._status_part(), separators=(",", ":"))
        if now != self._tag_status:
            self._tag_status = now
            self._tag_seq += 1
        return f"{self.start_id}-{self._tag_seq}"

    def poll_json(self, page: int) -> dict[str, Any]:
        out: dict[str, Any] = self._status_part()
        if page == 0:
            out["m"] = [-140.0] * 8
        elif 1 <= page <= 6:
            out["m"] = [-140.0]
        elif page == 8:
            out["m"] = [-140.0, -140.0]
        else:
            out["m"] = []
        out["pi"] = 50
        if self.push and page > 8:
            out["w"] = self.tag()
        if self.edit_status is not None:
            self.edit_status(out)
        return out

    # ------------------------------------------------------------------ the network player (20.17 on)
    @property
    def player(self) -> dict[str, Any]:
        """src.p as the fake holds it (``e`` as last set)."""
        return self.state["src"]["p"]

    def src_reply(self) -> dict[str, Any] | None:
        """``src`` as the preamp builds it: ``u`` once the USB device has started, ``p`` only while the player runs,
        ``e`` counted on while it plays."""
        src = self.state.get("src")
        if not isinstance(src, dict):
            return None
        out = copy.deepcopy(src)
        out.pop("u", None)
        if self.usb_started:  # the firmware's order: s, tone, n, usbfs (20.72 on), u, p
            head = {k: out.pop(k) for k in ("s", "tone", "n", "usbfs") if k in out}
            out = {**head, "u": self.usb_reply(), **out}
        if self.has_player:
            if not self.player_started:
                out.pop("p", None)
            else:
                p = out["p"]
                if p["st"] == "Playing":
                    p["e"] = round(p["e"] + (time.monotonic() - self._e_at), 1)
        return out

    def usb_reply(self) -> dict[str, Any]:
        """``src.u``: c a computer has the device configured (none while shut down), s it streams, r the rate, p it
        plays (USB chosen), n the rate line; from 20.82 i what it records and iw why silence (``_recording``)."""
        u = self.state["src"]["u"]
        c = 1 if u["c"] and not self.state["sd"] else 0
        s = 1 if c and u["s"] else 0
        if not c:
            n = "No computer"
        elif not s:
            n = "Not streaming"
        else:
            r = u["r"]
            n = (f"{r // 1000} kHz" if r % 1000 == 0 else f"{r // 1000}.{r % 1000 // 100} kHz") + " \u00b7 24-bit"
        out = {"c": c, "s": s, "r": u["r"], "p": 1 if s and self.state["src"]["s"] == 3 else 0, "n": n}
        if self.usb_records:
            i, why = self._recording(c)
            out["i"] = i
            if why is not None:
                out["iw"] = why
        return out

    def _recording(self, c: int) -> tuple[Any, str | None]:
        """``i`` and ``iw`` as the firmware has them: 0 with no computer; a recording in standby (not shut down: the
        device has left the computer then) receives silence, "standby", whatever else; else as the test set them
        (``set_usb(i=2, iw="a firmware upload")``). A value the firmware does not have (a later one's) goes as set."""
        u = self.state["src"]["u"]
        i = u.get("i", 0)
        if not c or not i:
            return 0, None
        if i in (1, 2) and self.state["sb"] and not (i == 2 and u.get("iw") in _BEFORE_STANDBY):
            return 2, "standby"
        if i == 2:
            return 2, str(u.get("iw") or "the clocks start")
        return i, None

    @property
    def usb_started(self) -> bool:
        """The USB device has started: ``src.u`` is reported."""
        return self._usb_started

    @usb_started.setter
    def usb_started(self, started: bool) -> None:
        self._usb_started = started
        self._usb_check()

    def set_usb(self, **keys: Any) -> None:
        """A change of the USB device (a computer attached or gone, a stream started, stopped or at another rate):
        ``c``, ``s``, ``r``; from 20.82 a recording: ``i`` (0, 1, 2) and ``iw`` (the reason while ``i`` is 2). Never
        moves ``r``; ``nr`` from 20.76 (``_usb_check``), before not at all."""
        if not self.usb_records and ({"i", "iw"} & set(keys)):
            raise ValueError("this firmware reports no recording (20.82 on)")
        if keys.get("i", 2) != 2:
            keys.setdefault("iw", None)  # the reason only while silent
        self.state["src"]["u"].update(keys)
        self._usb_check()

    def _usb_sig(self) -> tuple[Any, ...] | None:
        """What ``src.u`` shows now (None: not reported)."""
        if not (self._usb_started and isinstance(self.state.get("src"), dict) and "u" in self.state["src"]):
            return None
        return tuple(self.usb_reply().values())

    def _usb_check(self) -> None:
        """20.76 on, as the firmware's main loop does it each pass: the USB part not as last announced raises
        ``nr``, unless a raise was less than a second ago; then it is looked at again when the second is over, and
        raised if it still differs (a change undone inside the second raises nothing)."""
        if not self.usb_moves_nr:
            return
        sig = self._usb_sig()
        if sig == self._usb_shown:
            return
        now = time.monotonic()
        wait = self._usb_raised_at + self.usb_gap_s - now
        if wait > 0:
            if self._usb_timer is None:
                self.usb_held_back += 1
                with contextlib.suppress(RuntimeError):  # no running loop (a reply built outside a test): no timer
                    self._usb_timer = asyncio.get_running_loop().call_later(wait, self._usb_timer_due)
            return
        self._usb_shown = sig
        self._usb_raised_at = now
        self.usb_raises += 1
        self.state["nr"] = (self.state["nr"] + 1) & 0xFFFFFFFF

    def _usb_timer_due(self) -> None:
        self._usb_timer = None
        self._usb_check()

    def np_reply(self) -> dict[str, Any]:
        return {"nr": self.state["nr"], "src": self.src_reply()}

    def _now_e(self) -> float:
        p = self.player
        return p["e"] + (time.monotonic() - self._e_at) if p["st"] == "Playing" else p["e"]

    def set_player(self, **keys: Any) -> None:
        """A change of the player (a track, a state, a seek in the Lyrion app): src.p's keys, ``nr`` raised."""
        p = self.player
        if "e" not in keys:
            keys["e"] = round(self._now_e(), 1)
        p.update(keys)
        self._e_at = time.monotonic()
        self.state["nr"] = (self.state["nr"] + 1) & 0xFFFFFFFF

    def play_track(self, i: int, *, c: str = "lms", e: float = 0.0) -> None:
        """Track ``i`` of the playlist starts playing (the next one, a track picked in Lyrion)."""
        self.track = i % len(self.playlist)
        tr = self.playlist[self.track]
        self.set_player(st="Playing", c=c, e=e, f="FLAC 44.1/16", **tr)

    def _dropped(self, c: int) -> str | None:
        """20.34 on: why np:<c> (0: seek) cannot be carried out now, or None (docs/interface.md, section 10)."""
        p = self.player
        if p["c"] == "radio":
            if c == 0:
                return "a live stream"
            if c in (1, 6, 7) and p["st"] not in ("Playing", "Paused", "Buffering"):
                return "no station on"
            return None
        if p["c"] in ("lms", "") and not p["sv"]:
            return "no Lyrion server"
        return None

    def _transport(self, c: int) -> None:
        """What the player does with np:<c>, by who has it (docs/interface.md, section 10). Plain play (6) and pause
        (7) do nothing where the player is already so."""
        p = self.player
        who, st = p["c"], p["st"]
        going = st in ("Playing", "Buffering")
        if (c == 6 and going) or (c == 7 and not going):
            self.transport.append("nothing")
            return
        if c in (6, 7):
            c = 1  # what is left is the toggle's own case
        if who == "radio":
            if c == 1:
                if st in ("Playing", "Buffering"):
                    self._later("pause", st="Paused")
                elif st == "Paused":
                    self._later("play", st="Playing")
                else:
                    self.pending_radio_toggle = True  # kept: the next station starts paused
                    self.transport.append("kept")
            return
        if c == 1:
            # Lyrion: its own mode decides (playing -> pause, paused -> resume, stopped -> play); UPnP the same
            if st in ("Playing", "Buffering"):
                self._later("pause", st="Paused")
            elif st == "Paused":
                self._later("play", st="Playing")
            elif p["t"] or who == "lms":
                self._later("play", st="Playing", e=0.0)
        elif c == 2:
            self.track = (self.track + 1) % len(self.playlist)
            self._later("next", st="Playing", e=0.0, **self.playlist[self.track])
        elif c == 3:
            if who == "dlna":
                self._later("previous", e=0.0)  # UPnP: the track again from its start
            else:
                self.track = (self.track - 1) % len(self.playlist)
                self._later("previous", st="Playing", e=0.0, **self.playlist[self.track])
        elif c == 5:
            self._later("stop", st="Idle", e=0.0)

    def _radio_station(self, step: int) -> None:
        """ra:+ / ra:- : the next or previous station plays (raises r)."""
        ri = self.player["ri"]
        ri = 0 if ri < 0 else (ri + step) % len(self.stations)
        st = "Paused" if self.pending_radio_toggle else "Playing"
        self.pending_radio_toggle = False
        self.transport.append("station")
        self.set_player(c="radio", ri=ri, st=st, t=self.stations[ri], ar="", al="", d=0.0, e=0.0, cv="", au="")

    def _later(self, what: str, **keys: Any) -> None:
        self.transport.append(what)
        if self.player_delay > 0:

            async def later() -> None:
                await asyncio.sleep(self.player_delay)
                self.set_player(**keys)

            task = asyncio.get_running_loop().create_task(later())
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        else:
            self.set_player(**keys)

    def set_spdif(self, locked: bool, text: str) -> None:
        """What the once-a-second status read finds (changes no revision, as on the preamp)."""
        self.spdif_locked = 1 if locked else 0
        self.spdif_text = text

    def external_change(self, **values: Any) -> None:
        """A change from the page, the front panel or the remote: new values in the active preset, r bumped."""
        for k, v in values.items():
            if k in ("mv", "mu"):
                self.active[k] = v
            else:
                self.state[k] = v
        self._touch()

    # ------------------------------------------------------------------ commands
    def handle_set(self, cmds: str) -> int:
        """0 = applied, 2 = bad (400), 3 = shut down (409), as the preamp answers."""
        self._np_result = None
        if self.refuse_all_sets:
            return 2
        anything = False
        for tok in cmds.split(","):
            if ":" not in tok:
                continue
            key, val = tok.split(":", 1)
            if self.state["sd"]:
                if key == "shutdown" and _atoi(val) == 0:
                    self._request_power("on", None)
                    anything = True
                    continue
                if key == "fwprep":
                    anything = True
                    continue
                return 3
            if not self._apply_kv(key, val):
                return 2
            anything = True
        return 0 if anything else 2

    def _apply_kv(self, key: str, val: str) -> bool:
        v = _strtof(val)
        iv = _atoi(val)
        p = self.active
        if key == "shutdown":
            if iv:
                self._request_power("shutdown", None)
            return True
        if key == "standby":
            self._request_power("standby", 1 if iv else 0)
            return True
        if key == "master":
            mg = float(self.state.get("mg", 0))
            p["mv"] = _round01(min(max(v, MV_MIN), mg))
            p["mu"] = 0  # turning the volume unmutes
        elif key == "mute":
            p["mu"] = 1 if iv else 0
        elif key == "preset":
            a = 1 if iv else 0
            if a != self.state["a"]:
                self.state["a"] = a
                if self.active["mv"] > 0.0:
                    self.active["mv"] = 0.0  # a master above 0 dB comes back to 0 dB on a preset recall
        elif key == "src":
            if iv < 0 or iv > (3 if self.has_usb else 2) or "src" not in self.state:
                return False
            s = self.state["src"]
            if iv == 2:  # a step: S/PDIF, Network (, USB)
                iv = 1 if s["s"] == 0 else 3 if s["s"] == 1 and self.has_usb else 0
            started = self.has_player and self.player_started
            playing = started and self.player["st"] in ("Playing", "Paused", "Buffering")
            if iv == 3 and iv != s["s"] and playing:  # choosing USB stops what the network player plays
                if self.player["c"] == "radio":
                    self._later("stop", st="Idle", ri=-1, e=0.0)
                else:
                    self._later("stop", st="Idle", e=0.0)
            s["s"] = iv
        elif key in ("np", "seek", "ra"):
            if not (self.has_player and self.player_started):
                return False
            if key == "np":
                if iv not in ((1, 2, 3, 5, 6, 7) if self.plain_keys else (1, 2, 3, 5)):
                    return False
                p = self.player
                if self.drops:
                    radio_own = p["c"] == "radio" and iv in (2, 3, 5)  # the station list's own commands
                    why = None if radio_own else self._dropped(iv)
                    self._np_result = (0, why) if why else (1, "")
                    if why:
                        self.transport.append("dropped")
                        return True
                if p["c"] == "radio" and iv not in (1, 6, 7):
                    if iv == 5:
                        self._later("stop", st="Idle", ri=-1, e=0.0)
                    else:
                        self._radio_station(1 if iv == 2 else -1)
                        self._touch()  # a station step raises r, as ra:+ / ra:- do
                    return True
                self._transport(iv)
                return True  # np does not raise r
            if key == "seek":
                if not (0.0 <= v <= 86400.0):
                    return False
                if self.drops:
                    why = self._dropped(0)
                    self._np_result = (0, why) if why else (1, "")
                    if why:
                        self.transport.append("dropped")
                        return True
                if self.player["c"] != "radio":
                    self._later("seek", e=_round01(v))
                return True  # seek does not raise r
            if val in ("+", "-"):
                self._radio_station(1 if val == "+" else -1)
            elif iv < 0:
                self._later("stop", st="Idle", ri=-1, e=0.0)
            else:
                return False  # a station by number: not needed here
        elif key == "md.r":
            if iv < 1 or iv > NMODE:
                return False
            md = p["md"]
            m = iv - 1
            if not md["u"][m]:  # an empty mode starts as a copy of the current setup
                md["t"][m] = list(p["og"]["t"])
                md["m"][m] = sum(1 << g for g in range(NOG) if p["og"]["m"][g])
                md["u"][m] = 1
            else:
                p["og"]["t"] = list(md["t"][m])
                p["og"]["m"] = [1 if md["m"][m] & (1 << g) else 0 for g in range(NOG)]
            md["a"] = m
        elif len(key) >= 4 and key[0] == "o" and "1" <= key[1] <= str(NOG) and key[2] == ".":
            g = int(key[1]) - 1
            param = key[3:]
            if param == "t":
                p["og"]["t"][g] = _round01(min(max(v, OG_MIN), OG_MAX))
            elif param == "m":
                if iv < 0 or iv > 2:
                    return False
                p["og"]["m"][g] = (1 - p["og"]["m"][g]) if iv == 2 else iv
            else:
                return False  # names, solo: not needed by the integration
            self._mode_sync()
        else:
            return False  # anything else: this fake does not know it
        self._touch()
        self._usb_check()  # src: the stream plays or stops playing (u.p)
        return True

    def _mode_sync(self) -> None:
        """The active mode follows the groups' trims and mutes."""
        p = self.active
        md = p["md"]
        a = md["a"]
        if 0 <= a < NMODE and md["u"][a]:
            md["t"][a] = list(p["og"]["t"])
            md["m"][a] = sum(1 << g for g in range(NOG) if p["og"]["m"][g])

    def _request_power(self, what: str, value: int | None) -> None:
        if self.power_delay > 0:
            task = asyncio.get_running_loop().create_task(self._power_later(what, value))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        else:
            self._power(what, value)

    async def _power_later(self, what: str, value: int | None) -> None:
        await asyncio.sleep(self.power_delay)
        self._power(what, value)

    def _power(self, what: str, value: int | None) -> None:
        """The preamp's main loop carries out power on, shut down and standby."""
        self._power_now(what, value)
        self._usb_check()  # shut down: the device leaves the computer (u.c), and comes back

    def _power_now(self, what: str, value: int | None) -> None:
        s = self.state
        if what == "shutdown" and not s["sd"]:
            s["sd"], s["sb"], s["rs"] = 1, 1, 1
            self._touch()
        elif what == "on" and s["sd"]:
            s["sd"], s["sb"], s["rs"] = 0, 0, 0
            self._touch()
        elif what == "standby" and not s["sd"]:
            if value == 1 and not s["sb"]:
                s["sb"] = 1
                self._touch()
            elif value == 0 and s["sb"]:
                s["sb"] = 0
                self._touch()

    # ------------------------------------------------------------------ HTTP
    async def _handle(self, request: web.Request) -> web.StreamResponse:
        path = request.path  # percent-decoded once, as AsyncWebServerRequest::url()
        self.requests.append(path)
        if self.push and not self.wait_missing and (path == "/dsp/wait" or path.startswith("/dsp/wait/")):
            return await self._wait(request)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.mode == HANG:
                await self._release.wait()
                raise ConnectionResetError("fake preamp: stopped while hanging")
            if self.drop_next > 0:
                self.drop_next -= 1
                if request.transport is not None:
                    request.transport.abort()
                raise ConnectionResetError("fake preamp: connection dropped once")
            if self.mode == DROP:
                if request.transport is not None:
                    request.transport.abort()
                raise ConnectionResetError("fake preamp: connection dropped")
            if self.mode == CORE_NOT_STARTED:
                return web.json_response({"err": "core not started"}, status=503)
            if self.mode == BAD_REPLY:
                return web.Response(text="<html>not a preamp</html>", content_type="text/html")
            return self._route(path)
        finally:
            self.in_flight -= 1

    def _route(self, u: str) -> web.Response:
        def reply(code: int, body: dict[str, Any]) -> web.Response:
            return web.Response(
                status=code,
                text=json.dumps(body, separators=(",", ":")),
                content_type="application/json",
                headers={"Cache-Control": "no-store", "Accept-Ranges": "none"},
            )

        if u == "/dsp/state":
            return reply(200, self.state_json())
        if u == "/dsp/np" and self.has_player:
            return reply(200, self.np_reply())
        if u.startswith("/dsp/poll/"):
            return reply(200, self.poll_json(_atoi(u[10:])))
        if u.startswith("/dsp/set/"):
            r = self.handle_set(u[9:])
            if r == 3:
                return reply(409, {"err": "shutdown"})
            if r == 2:
                return reply(400, {"err": "bad"})
            body: dict[str, Any] = {"r": self.state["r"]}
            if self._np_result is not None:  # 20.34 on: whether the player took an np / seek
                ok, why = self._np_result
                body.update({"ok": 1} if ok else {"ok": 0, "why": why})
            return reply(200, body)
        return reply(404, {"err": "not found"})

    # ------------------------------------------------------------------ push: /dsp/wait/<tag>
    def _wait_reply(self, wa: int) -> web.Response:
        self.wait_answers.append(wa)
        body = {**self.poll_json(9), "wa": wa}
        return web.Response(
            text=json.dumps(body, separators=(",", ":")),
            content_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    @staticmethod
    def _gone(request: web.Request) -> bool:
        return request.transport is None or request.transport.is_closing()

    async def _end(self, request: web.Request) -> web.StreamResponse:
        """``"wa":4``: the preamp is about to restart. Sent with ``Connection: close``, and then the preamp sends no
        close of its own: the connection stays until the client closes it (counted) or the fake stops."""
        self.wait_answers.append(4)
        body = json.dumps({**self.poll_json(9), "wa": 4}, separators=(",", ":")).encode()
        head = (
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
        ).encode()
        assert request.transport is not None
        request.transport.write(head + body)
        while not self._gone(request):
            if self._release.is_set() or self._closing:
                break
            await asyncio.sleep(0.005)
        else:
            self.closed_after_end += 1
        if request.transport is not None:
            request.transport.abort()
        raise ConnectionResetError("fake preamp: restarting")

    async def _wait(self, request: web.Request) -> web.StreamResponse:
        """As the preamp: at once when the tag is not the present one, else held until the status changes or
        ``hold_s`` passes. 503 when the core has not started; nothing is held then."""
        if self.mode == HANG:
            await self._release.wait()
            raise ConnectionResetError("fake preamp: stopped while hanging")
        if self.mode == DROP:
            if request.transport is not None:
                request.transport.abort()
            raise ConnectionResetError("fake preamp: connection dropped")
        if self.mode == CORE_NOT_STARTED or self.wait_error == 503:
            return web.json_response({"err": "core not started"}, status=503)
        if self.wait_error == 500:
            return web.json_response({"err": "no memory"}, status=500)
        if self.wait_bad_reply:
            return web.json_response({"r": self.state["r"], "hello": "world"})
        if self.restarting:
            return await self._end(request)
        raw = request.raw_path.split("?", 1)[0].split("#", 1)[0]  # the raw path, not decoded, as the preamp reads it
        sent = raw[len("/dsp/wait/") :] if raw.startswith("/dsp/wait/") else ""
        tag = self.tag()
        if sent != tag:
            return self._wait_reply(0)
        # A held wait whose connection the client has closed is no longer held, even if its own check (every 5 ms)
        # has not come round yet: on a fast machine the next wait can arrive before it does.
        for other in [r for r in self._held if self._gone(r)]:
            self._let_go(other, closed_by_client=True)
        if self.held + self.others_held >= self.max_held:
            return self._wait_reply(3)
        self.held += 1
        self._held.append(request)
        self.max_held_seen = max(self.max_held_seen, self.held)
        loop = asyncio.get_running_loop()
        due = loop.time() + self.hold_s
        try:
            while True:
                await asyncio.sleep(0.005)
                if self._gone(request):
                    self._let_go(request, closed_by_client=True)
                    raise ConnectionResetError("fake preamp: the client closed a held wait")
                if self._closing or self._release.is_set():
                    if request.transport is not None:
                        request.transport.abort()
                    raise ConnectionResetError("fake preamp: gone while a wait was held")
                if self.restarting:
                    return await self._end(request)
                if self.wait_hangs:
                    continue
                if self.tag() != tag:
                    return self._wait_reply(1)
                if loop.time() >= due:
                    return self._wait_reply(2)
        finally:
            self._let_go(request, closed_by_client=False)

    def _let_go(self, request: web.Request, *, closed_by_client: bool) -> None:
        """A held wait ends: counted once, whoever sees it first."""
        if any(r is request for r in self._held):
            self._held = [r for r in self._held if r is not request]
            self.held -= 1
            if closed_by_client:
                self.waits_closed_by_client += 1

    async def restart(self, down: float = 0.2) -> None:
        """A planned restart: held waits answered "wa":4, then nothing answers for ``down`` s, then the preamp is
        back with a new start (a new tag, a new revision)."""
        self.restarting = True
        for _ in range(400):
            if self.held == 0:
                break
            await asyncio.sleep(0.005)
        await self.go_away()
        self.restarting = False
        await asyncio.sleep(down)
        self.state["r"] = random.getrandbits(32)
        await self.come_back()

    def make_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/{tail:.*}", self._handle)
        return app

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self._runner = web.AppRunner(self.make_app(), handle_signals=False, access_log=None, shutdown_timeout=1.0)
        await self._runner.setup()
        await self._listen(host, port)

    async def _listen(self, host: str, port: int) -> None:
        assert self._runner is not None
        self._site = web.TCPSite(self._runner, host, port)
        await self._site.start()
        server = self._site._server
        assert server is not None
        sock = server.sockets[0]  # type: ignore[union-attr]
        self.host, self.port = sock.getsockname()[0], sock.getsockname()[1]

    async def go_away(self) -> None:
        """The preamp restarts or is powered off: open connections close, new ones are refused."""
        if self._runner is not None:
            self._closing = True
            for _ in range(400):  # held waits end, with no reply
                if self.held == 0:
                    break
                await asyncio.sleep(0.005)
            await self._runner.cleanup()
            self._runner = None
            self._site = None
            self._closing = False

    async def come_back(self) -> None:
        """Answer again on the same port, after a new start: the status's tag starts again with a new first part."""
        if self._runner is None:
            self.start_id = f"{random.getrandbits(32) | 1:08x}"
            self._tag_seq = 0
            self._tag_status = None
            await self.start(self.host, self.port)

    async def stop(self) -> None:
        self._release.set()
        if self._usb_timer is not None:
            self._usb_timer.cancel()
            self._usb_timer = None
        for t in list(self._tasks):
            t.cancel()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"


async def _main() -> None:
    ap = argparse.ArgumentParser(description="A fake DSP Preamp (firmware 20.04's /dsp/ interface)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--delay", type=float, default=0.0, help="seconds before each reply")
    ap.add_argument("--model", action="store_true", help='report "model" and "api" as firmware 20.06 will')
    ap.add_argument("--firmware", default="20.04", choices=FIRMWARES, help="answer as this recorded firmware")
    args = ap.parse_args()
    fake = FakePreamp(report_model=args.model, firmware=args.firmware)
    fake.delay = args.delay
    await fake.start(args.host, args.port)
    print(f"Fake DSP Preamp on http://{fake.address}/dsp/state (Ctrl+C stops it)")
    try:
        await asyncio.Event().wait()
    finally:
        await fake.stop()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_main())
