"""A second model, for the tests only: a made-up "Test Speaker" over the same dsp-http protocol. Not a product;
not shipped. It is a registry entry and nothing more: data, with no entity class and no code of its own. The tests
add it to the model registry with nothing in the integration changed.

Against the DSP Preamp's defaults it has other keys and other commands for ``volume`` and ``mute``, and another
range for ``volume``. Its state is ``{"r", "model", "api", "fr", "id", "vol", "mt"}``, its status ``{"r"}``; its
commands ``vol:<dB>`` and ``mt:<0|1>``. Every other function's keys are absent from its replies, so it gets two
entities.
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
    protocol=DspHttp({"volume": Key("vol", command="vol:{value:.1f}"), "mute": Key("mt", command="mt:{value}")}),
    functions={"volume": {"min": -60.0, "max": 0.0, "step": 1.0}},
)


class FakeSpeaker:
    """The test speaker on 127.0.0.1, a free port."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "r": 7,
            "model": MODEL_NAME,
            "api": 1,
            "fr": "1.0",
            "id": "",
            "vol": -20.0,
            "mt": 0,
        }
        self.requests: list[str] = []
        self.host, self.port = "127.0.0.1", 0
        self._runner: web.AppRunner | None = None

    async def _handle(self, request: web.Request) -> web.Response:
        path = request.path
        self.requests.append(path)
        if path == "/dsp/state":
            body: dict[str, Any] = self.state
        elif path.startswith("/dsp/poll/"):
            body = {"r": self.state["r"]}
        elif path.startswith("/dsp/set/"):
            for tok in path[9:].split(","):
                key, val = tok.split(":", 1)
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
