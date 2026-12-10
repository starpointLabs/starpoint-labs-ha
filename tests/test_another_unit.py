"""A device that is not the entry's. Where the entry has a stored device ID (its unique ID, once the firmware reports
one) and the unit that answers at its address reports another, nothing it says is taken in and nothing is sent to
it: the entities go unavailable, and a notice in Repairs names both IDs' last four characters. It goes when the
entry's unit answers again, and with the entry. An entry without a stored ID (firmware before 20.06) works as
before. Discovery offers a second unit as a new device, whatever its name, and leaves the first entry alone."""

from __future__ import annotations

import json
from ipaddress import ip_address
from pathlib import Path

import pytest
from homeassistant.config_entries import SOURCE_ZEROCONF, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs import coordinator as coordinator_module
from custom_components.starpoint_labs.const import CONF_MODEL, CONF_PROTOCOL, DOMAIN
from custom_components.starpoint_labs.device import Command
from tests.conftest import tick
from tests.fake_preamp import FakePreamp
from tests.test_push import _setup, poll, until

VOLUME = "number.dsp_preamp_master_volume"
COMPONENT = Path(__file__).parents[1] / "custom_components" / "starpoint_labs"
MINE = "0200005E0001"  # the 20.08 recording's (made-up) ID: the entry's unit
OTHER = "020000A1B2C3"  # another unit (made up)


@pytest.fixture(autouse=True)
def short_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordinator_module, "PUSH_MARGIN", 0.5)
    monkeypatch.setattr(coordinator_module, "PUSH_RETRY", 0.3)


@pytest.fixture
async def fake20():
    f = FakePreamp(firmware="20.08")
    f.hold_s = 0.6
    await f.start()
    yield f
    await f.stop()


def _issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"another_device_{entry.entry_id}")


def _sets(fake: FakePreamp) -> list[str]:
    return [r for r in fake.requests if r.startswith("/dsp/set")]


def _unit(fake: FakePreamp, device_id: str) -> None:
    """Another unit answers at the address (or the entry's own again): its state reports this ID."""
    fake.state["id"] = device_id
    fake.external_change()


async def test_another_unit_is_not_shown_or_commanded(hass: HomeAssistant, fake20: FakePreamp) -> None:
    entry = await _setup(hass, fake20)  # unique ID 0200005e0001: the stored ID
    c = entry.runtime_data.coordinator
    await until(lambda: fake20.held == 1)
    _unit(fake20, OTHER)  # seen through the wait: r changed, so the state is read
    await until(lambda: hass.states.get(VOLUME).state == STATE_UNAVAILABLE)
    issue = _issue(hass, entry)
    assert issue is not None
    assert (issue.translation_key, issue.severity, issue.is_fixable) == (
        "another_device",
        ir.IssueSeverity.ERROR,
        False,
    )
    assert issue.translation_placeholders == {"name": entry.title, "expected": "0001", "found": "B2C3"}
    assert entry.unique_id == MINE.lower()  # the entry stays the first unit's
    # No command reaches it
    with pytest.raises(HomeAssistantError) as caught:
        await c.async_command(Command("volume", -20.0))
    assert caught.value.translation_key == "another_device"
    assert not _sets(fake20)
    # Not waited on; and while nothing changes, its state is not read again (the check costs no request)
    reads = fake20.requests.count("/dsp/state")
    for _ in range(3):
        await poll(hass, entry)
    assert fake20.requests.count("/dsp/state") == reads
    assert fake20.held == 0 and not c.waiting
    assert hass.states.get(VOLUME).state == STATE_UNAVAILABLE
    # The entry's unit answers again: shown, the notice gone, waited on again
    _unit(fake20, MINE)
    await poll(hass, entry)
    assert hass.states.get(VOLUME).state == "-34.5"
    assert _issue(hass, entry) is None
    await until(lambda: fake20.held == 1 and c.waiting)


async def test_set_up_against_another_unit(hass: HomeAssistant, fake20: FakePreamp) -> None:
    """At set-up: not set up (tried again later), the notice raised, the entry's unique ID unchanged."""
    fake20.state["id"] = OTHER
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="DSP Preamp (dsp-preamp.local)",
        data={CONF_HOST: fake20.host, CONF_PORT: fake20.port, CONF_MODEL: "dsp-preamp", CONF_PROTOCOL: "dsp-http"},
        unique_id=MINE.lower(),
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.unique_id == MINE.lower()
    assert _issue(hass, entry) is not None
    assert not _sets(fake20) and not [r for r in fake20.requests if r.startswith("/dsp/wait")]
    fake20.state["id"] = MINE
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert _issue(hass, entry) is None


async def test_an_entry_without_a_stored_id_works_as_before(
    hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp
) -> None:
    """Set up while the firmware reported no ID (20.04: the unique ID is the address): an ID that appears is taken
    as before, at the next set-up. From then on the entry has one, and another unit is told apart."""
    _unit(fake, OTHER)
    await tick(hass)
    assert hass.states.get(VOLUME).state != STATE_UNAVAILABLE and _issue(hass, entry) is None
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.unique_id == OTHER.lower()
    _unit(fake, "020000D4E5F6")
    await tick(hass)
    assert hass.states.get(VOLUME).state == STATE_UNAVAILABLE
    assert _issue(hass, entry).translation_placeholders["found"] == "E5F6"


async def test_the_notice_goes_with_the_entry(hass: HomeAssistant, fake20: FakePreamp) -> None:
    entry = await _setup(hass, fake20)
    _unit(fake20, OTHER)
    await until(lambda: _issue(hass, entry) is not None)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, entry) is None


def _announced(fake: FakePreamp, device_id: str, hostname: str) -> ZeroconfServiceInfo:
    """A unit as firmware 20.08 announces itself (docs/interface.md, section 4)."""
    return ZeroconfServiceInfo(
        ip_address=ip_address(fake.host),
        ip_addresses=[ip_address(fake.host)],
        hostname=hostname,
        name="DSP Preamp._starpoint-labs._tcp.local.",
        port=fake.port,
        type="_starpoint-labs._tcp.local.",
        properties={
            "model": "dsp-preamp",
            "product": "DSP Preamp",
            "id": device_id,
            "fr": "20.08",
            "proto": "dsp-http",
            "api": "1",
        },
    )


@pytest.fixture
async def two():
    """Two units, as two stand-ins on one address (two ports)."""
    a, b = FakePreamp(firmware="20.08"), FakePreamp(firmware="20.08")
    b.state["id"] = OTHER
    await a.start()
    await b.start()
    yield a, b
    await a.stop()
    await b.stop()


def _first_entry(hass: HomeAssistant, host: str, port: int) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"DSP Preamp ({host})",
        data={CONF_HOST: host, CONF_PORT: port, CONF_MODEL: "dsp-preamp", CONF_PROTOCOL: "dsp-http"},
        unique_id=MINE.lower(),
    )
    entry.add_to_hass(hass)
    return entry


async def _offered(hass: HomeAssistant, info: ZeroconfServiceInfo) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "zeroconf_confirm", result
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == OTHER.lower()
    await hass.async_block_till_done()


async def test_discovery_of_a_second_unit_with_the_same_name(hass: HomeAssistant, two) -> None:
    """The first unit set up by its address; the second announces the same name: a new device, the first entry's
    address unchanged."""
    a, b = two
    first = _first_entry(hass, a.host, a.port)
    await _offered(hass, _announced(b, OTHER, "dsp-preamp.local."))
    assert (first.data[CONF_HOST], first.data[CONF_PORT], first.unique_id) == (a.host, a.port, MINE.lower())


async def test_discovery_of_a_second_unit_that_took_the_first_s_name(hass: HomeAssistant, two) -> None:
    """The first unit added by name; the name now leads to the second unit (it has the higher address, so it took
    the name). The second unit is still a new device, not "already set up"; the first entry is left as it is."""
    _a, b = two
    first = _first_entry(hass, "localhost", b.port)  # the name leads to where the second unit answers
    await _offered(hass, _announced(b, OTHER, "dsp-preamp.local."))
    assert (first.data[CONF_HOST], first.data[CONF_PORT], first.unique_id) == ("localhost", b.port, MINE.lower())


def test_the_texts() -> None:
    for name in ("strings.json", "translations/en.json"):
        texts = json.loads((COMPONENT / name).read_text(encoding="utf-8"))
        issue = texts["issues"]["another_device"]
        assert "{name}" in issue["title"]
        for placeholder in ("{name}", "{expected}", "{found}"):
            assert placeholder in issue["description"]
            assert placeholder in texts["exceptions"]["another_device"]["message"]
