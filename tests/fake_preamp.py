"""A fake DSP Preamp: answers /dsp/state, /dsp/poll/<page> and /dsp/set/<commands> as firmware 20.04 does
(the default) or as 20.08 does (``firmware="20.08"``), for the keys the integration uses.

Built from the replies recorded from board 1 (tests/recorded/20.04/ and 20.08/) and from the firmware's
behaviour as docs/interface.md describes it. It keeps state, so a command changes what the next state shows, and it
can be slow, answer 503, send a bad reply, drop the connection (a restart) or stop listening.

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
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aiohttp import web

RECORDED = Path(__file__).parent / "recorded"
FIRMWARES = ("20.04", "20.08")  # the recordings there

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
        # Firmware 20.08 on: "w" (the status's tag) in the state and the status, "ws" in the state
        self.push = "ws" in base
        self.hold_s = int(base.get("ws", 25))
        self.start_id = "5e1f0a03"  # the first part of the tag; a new one at each restart (come_back)
        self._tag_seq = 0
        self._tag_status: str | None = None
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
            "nr": s.get("nr", 0),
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
        if u.startswith("/dsp/poll/"):
            return reply(200, self.poll_json(_atoi(u[10:])))
        if u.startswith("/dsp/set/"):
            r = self.handle_set(u[9:])
            if r == 3:
                return reply(409, {"err": "shutdown"})
            if r == 2:
                return reply(400, {"err": "bad"})
            return reply(200, {"r": self.state["r"]})
        return reply(404, {"err": "not found"})

    def make_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/{tail:.*}", self._handle)
        return app

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self._runner = web.AppRunner(self.make_app(), handle_signals=False, access_log=None)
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
            await self._runner.cleanup()
            self._runner = None
            self._site = None

    async def come_back(self) -> None:
        """Answer again on the same port."""
        if self._runner is None:
            await self.start(self.host, self.port)

    async def stop(self) -> None:
        self._release.set()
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
    args = ap.parse_args()
    fake = FakePreamp(report_model=args.model)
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
