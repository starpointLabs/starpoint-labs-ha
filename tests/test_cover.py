"""The cover at 300 px (owner, 2026-12-11): asked of Lyrion, which scales it, through Home Assistant's own image
proxy, against a stand-in Lyrion web server at the player's server address. A UPnP server's artwork is taken as it
is; the radio has none."""

from __future__ import annotations

import pytest
from aiohttp import web
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fake_preamp import FakePreamp
from tests.test_player import PLAYER, _c, _settle, short_times  # noqa: F401
from tests.test_usb_source import fake71, pushed71  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n-a-cover-"


@pytest.fixture
async def lyrion():
    """Lyrion's web port, as far as covers go: the paths it was asked for."""
    asked: list[str] = []

    async def image(request: web.Request) -> web.Response:
        asked.append(request.path)
        return web.Response(body=PNG, content_type="image/png")

    app = web.Application()
    app.router.add_get("/{tail:.*}", image)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    yield port, asked
    await runner.cleanup()


async def test_lyrion_s_cover_at_300_px(
    hass: HomeAssistant,
    hass_client,
    pushed71: MockConfigEntry,  # noqa: F811
    fake71: FakePreamp,  # noqa: F811
    lyrion: tuple[int, list[str]],
) -> None:
    port, asked = lyrion
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": PLAYER, "source": "Network"}, blocking=True
    )
    fake71.set_player(sv="127.0.0.1", hp=port)
    fake71.play_track(0)  # cover ID 47a4c547
    await _settle(hass, fake71)
    assert _c(pushed71).data.values["player"].cover == f"http://127.0.0.1:{port}/music/47a4c547/cover_300x300_o"
    picture = hass.states.get(PLAYER).attributes["entity_picture"]
    assert picture.startswith(f"/api/media_player_proxy/{PLAYER}?token=")  # the server's address stays hidden
    client = await hass_client()
    resp = await client.get(picture)
    assert resp.status == 200 and await resp.read() == PNG
    assert asked == ["/music/47a4c547/cover_300x300_o"]
    # A radio station or plugin artwork through Lyrion: Lyrion's image proxy, at the same size
    fake71.set_player(cv="", au="https://example.com/art.jpg")
    await _settle(hass, fake71)
    cover = _c(pushed71).data.values["player"].cover
    assert cover == f"http://127.0.0.1:{port}/imageproxy/https%3A%2F%2Fexample.com%2Fart.jpg/image_300x300_o"


async def test_upnp_artwork_is_taken_as_it_is(
    hass: HomeAssistant,
    pushed71: MockConfigEntry,  # noqa: F811
    fake71: FakePreamp,  # noqa: F811
) -> None:
    """A UPnP media server's albumArtURI has the size the server gives: nothing is asked of it."""
    fake71.set_player(c="dlna", st="Playing", au="http://192.0.2.146:8200/art/12.jpg")
    await _settle(hass, fake71)
    assert _c(pushed71).data.values["player"].cover == "http://192.0.2.146:8200/art/12.jpg"
