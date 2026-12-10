"""Shared fixtures. See tests/README.md for how the tests run on Windows."""

from __future__ import annotations

import sys
from datetime import timedelta

import pytest
import pytest_socket
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.starpoint_labs.const import CONF_MODEL, CONF_PROTOCOL, DOMAIN
from tests.fake_preamp import FakePreamp

if sys.platform == "win32":
    # Home Assistant's test plugin blocks socket creation before each test, but asyncio's event loop on Windows
    # needs a TCP socket pair of its own (there are no Unix sockets). Socket creation is left allowed here;
    # the plugin's other guard stays: connections only to 127.0.0.1 (socket_allow_hosts).
    def _keep_sockets(allow_unix_socket: bool = False) -> None:
        return None

    pytest_socket.disable_socket = _keep_sockets


@pytest.fixture(autouse=True)
def local_sockets(socket_enabled):
    """Every test talks to a fake device on 127.0.0.1 that it starts itself. Home Assistant's test plugin blocks
    creating sockets unless a test asks for them, as its own HTTP tests do (``socket_enabled``); its other guard
    stays: connections only to 127.0.0.1."""
    return


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components/starpoint_labs in every test."""
    return


@pytest.fixture
async def fake():
    """A fake preamp on 127.0.0.1, a free port, with board 1's recorded state."""
    f = FakePreamp()
    await f.start()
    yield f
    await f.stop()


@pytest.fixture
async def entry(hass: HomeAssistant, fake: FakePreamp) -> MockConfigEntry:
    """The integration set up against the fake preamp."""
    e = MockConfigEntry(
        domain=DOMAIN,
        title="DSP Preamp (127.0.0.1)",
        data={CONF_HOST: fake.host, CONF_PORT: fake.port, CONF_MODEL: "dsp-preamp", CONF_PROTOCOL: "dsp-http"},
        unique_id=f"{fake.host}:{fake.port}",
    )
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    return e


async def tick(hass: HomeAssistant, seconds: float = 3.1) -> None:
    """Let the poll interval pass and the coordinator's refresh finish."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)
