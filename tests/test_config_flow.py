"""The config flow: a good host, a wrong one, not a device, models it takes and refuses, already set up, and
discovery."""

from __future__ import annotations

from ipaddress import ip_address

import pytest
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs.const import CONF_MODEL, CONF_PROTOCOL, DOMAIN
from tests.fake_preamp import BAD_REPLY, CORE_NOT_STARTED, FakePreamp


async def _user(hass: HomeAssistant, host: str, port: int):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host, CONF_PORT: port})


async def test_good_host(hass: HomeAssistant, fake: FakePreamp) -> None:
    result = await _user(hass, fake.host, fake.port)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"DSP Preamp ({fake.host})"
    assert result["data"] == {
        CONF_HOST: fake.host,
        CONF_PORT: fake.port,
        CONF_MODEL: "dsp-preamp",
        CONF_PROTOCOL: "dsp-http",
    }
    # 20.04 has no device ID: the host is the unique ID
    assert result["result"].unique_id == f"{fake.host}:{fake.port}"
    await hass.async_block_till_done()
    assert hass.states.get("number.dsp_preamp_master_volume").state == "-30.0"
    # The check sent no command
    assert not [r for r in fake.requests if r.startswith("/dsp/set/")]


async def test_the_device_id_is_the_unique_id_once_the_firmware_has_one(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.state["id"] = "020000A1B2C3"
    result = await _user(hass, fake.host, fake.port)
    assert result["result"].unique_id == "020000a1b2c3"


async def test_wrong_host(hass: HomeAssistant, fake: FakePreamp) -> None:
    await fake.go_away()  # nothing listens there
    result = await _user(hass, fake.host, fake.port)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    # The user can correct it in the same form
    await fake.come_back()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: fake.host, CONF_PORT: fake.port}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_not_a_preamp(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.mode = BAD_REPLY
    result = await _user(hass, fake.host, fake.port)
    assert result["errors"] == {"base": "not_a_device"}


async def test_json_but_not_a_preamp(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.state = {"hello": "world", "r": 1, "rs": 0, "sb": 0, "sd": 0}
    result = await _user(hass, fake.host, fake.port)
    assert result["errors"] == {"base": "not_a_device"}


async def test_core_not_started(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.mode = CORE_NOT_STARTED
    result = await _user(hass, fake.host, fake.port)
    assert result["errors"] == {"base": "busy"}


async def test_already_set_up(hass: HomeAssistant, fake: FakePreamp) -> None:
    MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: fake.host, CONF_PORT: fake.port}, unique_id=f"{fake.host}:{fake.port}"
    ).add_to_hass(hass)
    result = await _user(hass, fake.host, fake.port)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_already_set_up_under_another_name(hass: HomeAssistant, fake: FakePreamp) -> None:
    """The same preamp by name and by address: the second is refused."""
    MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: "localhost", CONF_PORT: fake.port}, unique_id=f"localhost:{fake.port}"
    ).add_to_hass(hass)
    result = await _user(hass, fake.host, fake.port)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


def _discovery(fake: FakePreamp, hostname: str = "dsp-preamp.local.") -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address(fake.host),
        ip_addresses=[ip_address(fake.host)],
        hostname=hostname,
        name="DSP Preamp._http._tcp.local.",
        port=fake.port,
        type="_http._tcp.local.",
        properties={},
    )


async def test_discovery(hass: HomeAssistant, fake: FakePreamp) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(fake)
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "zeroconf_confirm"
    assert result["description_placeholders"]["firmware"] == "20.04"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "DSP Preamp (dsp-preamp.local)"
    assert result["data"] == {
        CONF_HOST: fake.host,
        CONF_PORT: fake.port,
        CONF_MODEL: "dsp-preamp",
        CONF_PROTOCOL: "dsp-http",
    }
    assert result["result"].unique_id == f"dsp-preamp.local:{fake.port}"


async def test_discovery_of_one_already_set_up(hass: HomeAssistant, fake: FakePreamp) -> None:
    MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: fake.host, CONF_PORT: fake.port}, unique_id=f"{fake.host}:{fake.port}"
    ).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(fake)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_discovery_of_something_else(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.mode = BAD_REPLY
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(fake)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_a_device"


async def test_setup_waits_for_a_preamp_that_is_away(hass: HomeAssistant, fake: FakePreamp) -> None:
    from homeassistant.config_entries import ConfigEntryState

    e = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: fake.host, CONF_PORT: fake.port, CONF_MODEL: "dsp-preamp", CONF_PROTOCOL: "dsp-http"},
        unique_id="x",
    )
    e.add_to_hass(hass)
    await fake.go_away()
    await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert e.state is ConfigEntryState.SETUP_RETRY


async def test_an_unknown_model_with_api_is_taken(hass: HomeAssistant, fake: FakePreamp) -> None:
    """docs/interface.md, section 7: identified through dsp-http, reports model and api, api not newer than 1."""
    fake.state["model"], fake.state["api"] = "mystery-box", 1
    result = await _user(hass, fake.host, fake.port)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"mystery-box ({fake.host})"
    assert result["data"] == {
        CONF_HOST: fake.host,
        CONF_PORT: fake.port,
        CONF_MODEL: "mystery-box",
        CONF_PROTOCOL: "dsp-http",
    }
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(result["result"].entry_id)


@pytest.mark.parametrize(
    ("reported", "shown"),
    [
        ({"model": "mystery-box", "api": 2}, "mystery-box"),  # an unknown model, an api too new
        ({"model": "dsp-preamp", "api": 2}, "dsp-preamp"),  # a known model, an api too new
        ({"model": "dsp-preamp", "api": 2, "product": "DSP Preamp"}, "DSP Preamp"),
        ({"model": "mystery-box"}, "mystery-box"),  # an unknown model without api
    ],
)
async def test_refused_with_the_update_text(hass: HomeAssistant, fake: FakePreamp, reported, shown) -> None:
    fake.state.update(reported)
    result = await _user(hass, fake.host, fake.port)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported"}
    assert result["description_placeholders"]["model"] == shown
    assert fake.requests == ["/dsp/state"]  # asked what it is, nothing more
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_a_preamp_without_model_is_a_dsp_preamp(hass: HomeAssistant, fake: FakePreamp) -> None:
    """Firmware 20.04 and 20.05 report no "model": the DSP Preamp's keys make it one."""
    assert "model" not in fake.state
    result = await _user(hass, fake.host, fake.port)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MODEL] == "dsp-preamp"


async def test_a_preamp_that_reports_its_model(hass: HomeAssistant) -> None:
    """Firmware 20.06: "model": "dsp-preamp", "api": 1 and a device ID in the state."""
    fake = FakePreamp(report_model=True)
    fake.state["id"] = "020000A1B2C3"
    await fake.start()
    try:
        result = await _user(hass, fake.host, fake.port)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_MODEL] == "dsp-preamp"
        assert result["result"].unique_id == "020000a1b2c3"
        await hass.async_block_till_done()
        assert hass.states.get("number.dsp_preamp_master_volume").state == "-30.0"
    finally:
        await hass.config_entries.async_unload(result["result"].entry_id)
        await fake.stop()


def _announcement(fake: FakePreamp, **txt: str) -> ZeroconfServiceInfo:
    """DSP Preamp firmware 20.06 and later: its own service, with TXT records (as seen from 20.08)."""
    return ZeroconfServiceInfo(
        ip_address=ip_address(fake.host),
        ip_addresses=[ip_address(fake.host)],
        hostname="dsp-preamp.local.",
        name="DSP Preamp._starpoint-labs._tcp.local.",
        port=fake.port,
        type="_starpoint-labs._tcp.local.",
        properties=txt,
    )


async def test_discovery_with_txt_records(hass: HomeAssistant) -> None:
    fake = FakePreamp(report_model=True)
    fake.state["id"] = "020000A1B2C3"
    await fake.start()
    try:
        info = _announcement(fake, model="dsp-preamp", id="020000A1B2C3", fr="20.06", proto="dsp-http", api="1")
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info)
        assert result["type"] is FlowResultType.FORM and result["step_id"] == "zeroconf_confirm"
        assert result["description_placeholders"]["model"] == "DSP Preamp"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["result"].unique_id == "020000a1b2c3"
        assert result["data"][CONF_MODEL] == "dsp-preamp"
        await hass.async_block_till_done()
        # Announced again (a new address, or the other service): known by its ID, nothing asked of it
        before = len(fake.requests)
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info)
        assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
        assert len(fake.requests) == before or set(fake.requests[before:]) <= {"/dsp/poll/9"}
    finally:
        await hass.config_entries.async_unload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
        await fake.stop()


@pytest.mark.parametrize(
    ("txt", "shown"),
    [
        ({"model": "mystery-box"}, "mystery-box"),  # an unknown model without api
        ({"model": "mystery-box", "product": "Mystery Box", "api": "2", "proto": "dsp-http"}, "Mystery Box"),
        ({"model": "dsp-preamp", "api": "2", "proto": "dsp-http"}, "dsp-preamp"),  # a known model, api too new
        ({"proto": "ble-x"}, "ble-x"),  # a protocol this version does not have
        ({"model": "dsp-preamp", "proto": "ble-x", "api": "1"}, "dsp-preamp"),
    ],
)
async def test_discovery_refused_from_the_txt_records(hass: HomeAssistant, fake: FakePreamp, txt, shown) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_announcement(fake, **txt)
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "unsupported"
    assert result["description_placeholders"] == {"model": shown}
    assert fake.requests == []  # refused from the announcement alone


async def test_discovery_of_an_unknown_model_that_reports_its_api(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.state.update(model="mystery-box", api=1, product="Mystery Box", id="020000D4E5F6")
    info = _announcement(fake, model="mystery-box", product="Mystery Box", id="020000D4E5F6", proto="dsp-http", api="1")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "zeroconf_confirm"
    assert result["description_placeholders"]["model"] == "Mystery Box"
    flow = next(f for f in hass.config_entries.flow.async_progress() if f["flow_id"] == result["flow_id"])
    assert flow["context"]["title_placeholders"] == {"name": "Mystery Box (dsp-preamp.local)"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Mystery Box (dsp-preamp.local)"
    assert result["data"][CONF_MODEL] == "mystery-box"
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(result["result"].entry_id)


async def test_setup_of_an_entry_for_a_protocol_this_version_lacks(hass: HomeAssistant, fake: FakePreamp) -> None:
    from homeassistant.config_entries import ConfigEntryState

    e = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: fake.host, CONF_PORT: fake.port, CONF_MODEL: "mystery-box", CONF_PROTOCOL: "ble-x"},
        unique_id="y",
    )
    e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert e.state is ConfigEntryState.SETUP_ERROR
    assert e.reason == "This device (mystery-box) needs a newer version of the integration: update Starpoint Labs"
    assert fake.requests == []


async def test_setup_of_a_dsp_preamp_whose_api_is_too_new(hass: HomeAssistant, fake: FakePreamp) -> None:
    """docs/interface.md, section 7: an existing entry, after a firmware update to an interface version this
    version lacks."""
    from homeassistant.config_entries import ConfigEntryState

    fake.state.update(model="dsp-preamp", api=2)
    e = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: fake.host, CONF_PORT: fake.port, CONF_MODEL: "dsp-preamp", CONF_PROTOCOL: "dsp-http"},
        unique_id="z",
    )
    e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert e.state is ConfigEntryState.SETUP_ERROR
    assert "needs a newer version of the integration" in (e.reason or "")
    assert not [r for r in fake.requests if r.startswith("/dsp/set/")]


async def test_discovery_as_board_1_on_20_08_announces_itself(hass: HomeAssistant) -> None:
    """Both services carry the same six TXT records (seen with dns-sd on 20.08); the state is the 20.08
    recording. The entry is known by the device ID from the announcement, and named by the product."""
    fake = FakePreamp(firmware="20.08")
    await fake.start()
    txt = {
        "api": "1",
        "proto": "dsp-http",
        "fr": "20.08",
        "id": "0200005E0001",
        "product": "DSP Preamp",
        "model": "dsp-preamp",
    }
    try:
        for service in ("_starpoint-labs._tcp.local.", "_http._tcp.local."):
            info = ZeroconfServiceInfo(
                ip_address=ip_address(fake.host),
                ip_addresses=[ip_address(fake.host)],
                hostname="dsp-preamp.local.",
                name=f"DSP Preamp.{service}",
                port=fake.port,
                type=service,
                properties=txt,
            )
            result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info)
            if service.startswith("_starpoint"):
                assert result["type"] is FlowResultType.FORM and result["step_id"] == "zeroconf_confirm"
                assert result["description_placeholders"]["firmware"] == "20.08"
                result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
                assert result["type"] is FlowResultType.CREATE_ENTRY
                assert result["title"] == "DSP Preamp (dsp-preamp.local)"
                assert result["result"].unique_id == "0200005e0001"
                await hass.async_block_till_done()
                assert hass.states.get("number.dsp_preamp_master_volume").state == "-34.5"
            else:  # the same device on the other service: known by its ID
                assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    finally:
        await hass.config_entries.async_unload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
        await fake.stop()
