"""The repair notice (Repairs): a device that reports a newer interface version than the integration knows, seen
while its entry runs (a firmware update under it), gets a notice to update the integration. It names the device;
it goes once the integration knows that version (the device back on a version it knows, or a newer integration
set up), and with the entry. Set-up and the config flow behave as before (tests/test_config_flow.py)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs import coordinator as coordinator_module
from custom_components.starpoint_labs.const import DOMAIN
from custom_components.starpoint_labs.protocols import dsp_http
from tests.conftest import tick
from tests.fake_preamp import FakePreamp
from tests.test_push import _setup, until

VOLUME = "number.dsp_preamp_master_volume"
COMPONENT = Path(__file__).parents[1] / "custom_components" / "starpoint_labs"


def _issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"newer_api_{entry.entry_id}")


async def _newer_firmware(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.state.update(model="dsp-preamp", api=2)
    fake.external_change()
    await tick(hass)


async def test_no_notice_while_the_interface_is_known(hass: HomeAssistant, entry, fake: FakePreamp) -> None:
    await tick(hass)
    assert _issue(hass, entry) is None


async def test_a_newer_interface_while_running_raises_the_notice(hass: HomeAssistant, entry, fake: FakePreamp) -> None:
    await _newer_firmware(hass, fake)
    assert hass.states.get(VOLUME).state == "unavailable"
    issue = _issue(hass, entry)
    assert issue is not None
    assert (issue.translation_key, issue.severity, issue.is_fixable, issue.is_persistent) == (
        "newer_api",
        ir.IssueSeverity.ERROR,
        False,
        True,
    )
    assert issue.translation_placeholders == {"name": entry.title, "api": "2", "known": "1"}


async def test_the_notice_goes_when_the_device_is_back_on_a_known_version(
    hass: HomeAssistant, entry, fake: FakePreamp
) -> None:
    await _newer_firmware(hass, fake)
    assert _issue(hass, entry) is not None
    fake.state["api"] = 1  # the firmware put back
    fake.external_change()
    await tick(hass)
    assert hass.states.get(VOLUME).state != "unavailable"
    assert _issue(hass, entry) is None


async def test_the_notice_stays_over_a_refused_set_up_and_goes_with_a_newer_integration(
    hass: HomeAssistant, entry, fake: FakePreamp, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _newer_firmware(hass, fake)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR  # set-up refuses, as in 0.2.0
    assert _issue(hass, entry) is not None
    monkeypatch.setattr(dsp_http, "API", 2)  # the integration updated: it knows version 2
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert _issue(hass, entry) is None


async def test_the_notice_goes_with_the_entry(hass: HomeAssistant, entry, fake: FakePreamp) -> None:
    await _newer_firmware(hass, fake)
    assert _issue(hass, entry) is not None
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, entry) is None


async def test_unloading_leaves_the_notice(hass: HomeAssistant, entry, fake: FakePreamp) -> None:
    """Home Assistant's rule: a notice is not removed on unload (the device still needs the newer integration)."""
    await _newer_firmware(hass, fake)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, entry) is not None


async def test_seen_by_a_wait_too(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """With push (firmware 20.08 on) the change comes through the wait; the notice is the same."""
    monkeypatch.setattr(coordinator_module, "PUSH_MARGIN", 0.5)
    monkeypatch.setattr(coordinator_module, "PUSH_RETRY", 0.3)
    fake = FakePreamp(firmware="20.08")
    fake.hold_s = 0.6
    await fake.start()
    try:
        entry = await _setup(hass, fake)
        await until(lambda: fake.held == 1)
        fake.state["api"] = 2
        fake.external_change()
        await until(lambda: _issue(hass, entry) is not None)
        assert hass.states.get(VOLUME).state == "unavailable"
        assert _issue(hass, entry).translation_placeholders["api"] == "2"
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await asyncio.sleep(0)
    finally:
        await fake.stop()


def test_the_notice_texts() -> None:
    for name in ("strings.json", "translations/en.json"):
        texts = json.loads((COMPONENT / name).read_text(encoding="utf-8"))["issues"]["newer_api"]
        assert "{name}" in texts["title"]
        for placeholder in ("{name}", "{api}", "{known}"):
            assert placeholder in texts["description"]
