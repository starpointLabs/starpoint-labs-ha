"""A second model, for the tests only: a made-up "Test Speaker" over the same dsp-http protocol. Not a product;
not shipped. It is a registry entry and nothing more: data, with no entity class and no code of its own. The tests
add it to the model registry with nothing in the integration changed.

Against the DSP Preamp's defaults it has other keys and other commands for ``volume`` and ``mute``, and another
range for ``volume``. Its state is ``{"r", "model", "api", "fr", "id", "vol", "mt"}``, its status ``{"r"}``; its
commands ``vol:<dB>`` and ``mt:<0|1>``. Every other function's keys are absent from its replies, so it gets two
entities.

Made with ``source=True`` it also reports a source of its own (``in``, two inputs, ``in:<0|1>``), with no player;
with ``player=True`` a player of its own (``pl``, read alone at ``/dsp/np`` when ``nr`` moves) with plain play and
pause keys and no cover.
"""

from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from custom_components.starpoint_labs.models import Model
from custom_components.starpoint_labs.protocols.dsp_http import DspHttp, Key

MODEL_NAME = "test-speaker"

TEST_SPEAKER = Model(
    name=MODEL_NAME,
    display_name="Test Speaker",
    protocol=DspHttp(
        {
            "volume": Key("vol", command="vol:{value:.1f}"),
            "mute": Key("mt", command="mt:{value}"),
            "source": Key("in", command="in:{value}"),
            "player": Key(
                "pl",
                part=True,
                player=True,
                actions={
                    "play": "pl:1",
                    "pause": "pl:2",
                    "stop": "pl:5",
                    "next": "pl:3",
                    "previous": "pl:4",
                    "seek": "pos:{value:.0f}",
                },
            ),
        }
    ),
    functions={"volume": {"min": -60.0, "max": 0.0, "step": 1.0}, "source": {"options": ("Optical", "Bluetooth")}},
)


class FakeSpeaker:
    """The test speaker on 127.0.0.1, a free port."""

    def __init__(self, *, source: bool = False, player: bool = False) -> None:
        self.state: dict[str, Any] = {
            "r": 7,
            "model": MODEL_NAME,
            "api": 1,
            "fr": "1.0",
            "id": "",
            "vol": -20.0,
            "mt": 0,
        }
        if source:
            self.state["in"] = 0
        self.nr = 0
        if player:  # a player with no cover: no server, no cover ID, no artwork address
            self.state["pl"] = {"st": "Playing", "c": "lms", "t": "A Song", "ar": "An Artist", "al": ""}
            self.state["pl"].update(d=200.0, e=5.0)
        self.requests: list[str] = []
        self.host, self.port = "127.0.0.1", 0
        self._runner: web.AppRunner | None = None

    async def _handle(self, request: web.Request) -> web.Response:
        path = request.path
        self.requests.append(path)
        if path == "/dsp/state":
            body: dict[str, Any] = {**self.state, "nr": self.nr} if "pl" in self.state else self.state
        elif path.startswith("/dsp/poll/"):
            body = {"r": self.state["r"], "nr": self.nr} if "pl" in self.state else {"r": self.state["r"]}
        elif path == "/dsp/np" and "pl" in self.state:
            body = {"nr": self.nr, "pl": self.state["pl"]}
        elif path.startswith("/dsp/set/"):
            for tok in path[9:].split(","):
                key, val = tok.split(":", 1)
                if key == "pl":  # plain keys: 1 play, 2 pause, 3 next, 4 previous, 5 stop
                    st = {1: "Playing", 2: "Paused", 5: "Idle"}.get(int(val))
                    if st is not None:
                        self.state["pl"]["st"] = st
                    self.nr += 1
                elif key == "pos":
                    self.state["pl"]["e"] = float(val)
                    self.nr += 1
                else:
                    self.state[key] = float(val) if key == "vol" else int(val)
                    self.state["r"] += 1
            body = {"r": self.state["r"]}
        else:
            return web.Response(status=404, text='{"err":"not found"}', content_type="application/json")
        return web.Response(text=json.dumps(body), content_type="application/json")

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/{tail:.*}", self._handle)
        self._runner = web.AppRunner(app, handle_signals=False, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.host, 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
