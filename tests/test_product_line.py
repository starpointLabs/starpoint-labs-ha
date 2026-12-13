"""The product line (docs/interface.md, sections 1, 7 and 8): a device gets the functions its replies carry; a
model the integration does not know is taken when it reports its model and interface version; a product's entry
is data (the test-only second model, tests/second_model.py); reserved IDs are refused; no shipped entity class
belongs to one product; the device's name and model come from what it reports. And what the shipped folder may
contain."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, CONF_PORT, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs import models
from custom_components.starpoint_labs.const import CONF_MODEL, CONF_PROTOCOL, DOMAIN
from custom_components.starpoint_labs.functions import FUNCTIONS, RESERVED
from custom_components.starpoint_labs.models import Model
from custom_components.starpoint_labs.protocols.dsp_http import DspHttp, Key
from tests.fake_preamp import FakePreamp
from tests.second_model import MODEL_NAME, TEST_SPEAKER, FakeSpeaker

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components" / "starpoint_labs"


async def _add(hass: HomeAssistant, host: str, port: int):
    """Through the config flow, as a user would."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host, CONF_PORT: port})
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result


def _entities(hass: HomeAssistant, entry_id: str) -> dict[str, er.RegistryEntry]:
    return {e.entity_id: e for e in er.async_entries_for_config_entry(er.async_get(hass), entry_id)}


def _device(hass: HomeAssistant, entry_id: str) -> dr.DeviceEntry:
    devices = [
        d
        for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
        if (DOMAIN, entry_id) in d.identifiers
    ]
    assert len(devices) == 1
    return devices[0]


@pytest.fixture
async def started():
    """Fake preamps made in a test, stopped after it."""
    fakes: list[FakePreamp] = []

    async def make(**kwargs) -> FakePreamp:
        f = FakePreamp(**kwargs)
        await f.start()
        fakes.append(f)
        return f

    yield make
    for f in fakes:
        await f.stop()


# --------------------------------------------------------------------------- what the replies lack
async def test_no_mode_list_no_mode(hass: HomeAssistant, started) -> None:
    # It reports its model: without one, a state with no mode list is not recognised as a DSP Preamp's
    fake = await started(report_model=True)
    fake.edit_state = lambda out: out.pop("md")
    result = await _add(hass, fake.host, fake.port)
    ids = set(_entities(hass, result["result"].entry_id))
    assert "select.dsp_preamp_output_group_mode" not in ids
    assert "sensor.dsp_preamp_output_group_mode_name" not in ids
    assert len(ids) == 19


async def test_two_groups_in_place_of_four(hass: HomeAssistant, fake: FakePreamp) -> None:
    def two(out):
        for k in ("n", "t", "m"):
            out["og"][k] = out["og"][k][:2]

    fake.edit_state = two
    result = await _add(hass, fake.host, fake.port)
    ids = set(_entities(hass, result["result"].entry_id))
    for kind in ("number.dsp_preamp_output_group_{}_trim", "switch.dsp_preamp_output_group_{}_mute"):
        assert {kind.format(1), kind.format(2)} <= ids
        assert not {kind.format(3), kind.format(4)} & ids
    assert "sensor.dsp_preamp_output_group_3_name" not in ids
    assert len(ids) == 15
    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: "number.dsp_preamp_output_group_2_trim", "value": -3}, blocking=True
    )
    assert "/dsp/set/o2.t:-3.0" in fake.requests


async def test_a_status_without_the_input_keys(hass: HomeAssistant, fake: FakePreamp) -> None:
    fake.edit_status = lambda out: [out.pop("k"), out.pop("s")]
    result = await _add(hass, fake.host, fake.port)
    ids = set(_entities(hass, result["result"].entry_id))
    assert "binary_sensor.dsp_preamp_spdif_locked" not in ids
    assert "sensor.dsp_preamp_spdif_input_sample_rate" not in ids
    assert len(ids) == 19


async def test_nothing_appears_or_goes_between_set_ups(hass: HomeAssistant, started) -> None:
    from tests.conftest import tick

    fake = await started(report_model=True)
    fake.edit_state = lambda out: out.pop("md")
    result = await _add(hass, fake.host, fake.port)
    entry = result["result"]
    fake.edit_state = None  # a firmware update adds the modes
    fake.external_change(fr="20.05")
    await tick(hass)
    assert "select.dsp_preamp_output_group_mode" not in _entities(hass, entry.entry_id)
    assert await hass.config_entries.async_reload(entry.entry_id)  # shown after a reload (README)
    await hass.async_block_till_done()
    assert hass.states.get("select.dsp_preamp_output_group_mode") is not None
    assert len(_entities(hass, entry.entry_id)) == 21


# --------------------------------------------------------------------------- a model it does not know
GENERIC = {
    "number.mystery_amp_volume": ("Volume", "-30.0"),
    "number.mystery_amp_group_1_trim": ("Group 1 Trim", "0.0"),
    "number.mystery_amp_group_4_trim": ("Group 4 Trim", "0.0"),
    "switch.mystery_amp_mute": ("Mute", STATE_OFF),
    "switch.mystery_amp_standby": ("Standby", STATE_OFF),
    "switch.mystery_amp_shutdown": ("Shutdown", STATE_OFF),
    "switch.mystery_amp_group_2_mute": ("Group 2 Mute", STATE_OFF),
    "select.mystery_amp_preset": ("Preset", "A"),
    "select.mystery_amp_mode": ("Mode", "unknown"),
    "sensor.mystery_amp_mode_name": ("Mode Name", "None"),
    "sensor.mystery_amp_group_3_name": ("Group 3 Name", "GROUP 3"),
    "sensor.mystery_amp_input_format": ("Input Format", "No signal"),
    "binary_sensor.mystery_amp_input_signal": ("Input Signal", STATE_OFF),
}


@pytest.mark.parametrize("product", [None, "Mystery Amp"])
async def test_an_unknown_model_with_api_1(hass: HomeAssistant, started, product) -> None:
    fake = await started(product=product)
    fake.state.update(model="mystery-amp", api=1)
    assert "mystery-amp" not in models.MODELS
    result = await _add(hass, fake.host, fake.port)
    shown = product or "mystery-amp"
    assert result["title"] == f"{shown} ({fake.host})"
    entry = result["result"]
    assert entry.data == {
        CONF_HOST: fake.host,
        CONF_PORT: fake.port,
        CONF_MODEL: "mystery-amp",
        CONF_PROTOCOL: "dsp-http",
    }
    entities = _entities(hass, entry.entry_id)
    assert len(entities) == 21
    for entity_id, (name, value) in GENERIC.items():
        st = hass.states.get(entity_id)
        assert st is not None, entity_id
        assert (st.name, st.state) == (f"{shown} {name}", value), entity_id
    assert entities["number.mystery_amp_group_1_trim"].unique_id == f"{entry.entry_id}_group_trim_1"
    device = _device(hass, entry.entry_id)
    assert (device.name, device.model, device.model_id) == (shown, shown, "mystery-amp")
    # The defaults' commands
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: "switch.mystery_amp_mute"}, blocking=True)
    assert "/dsp/set/mute:1" in fake.requests
    assert hass.states.get("switch.mystery_amp_mute").state == STATE_ON


# --------------------------------------------------------------------------- a product's entry is data
@pytest.fixture
async def speaker(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(models.MODELS, MODEL_NAME, TEST_SPEAKER)
    f = FakeSpeaker()
    await f.start()
    yield f
    await f.stop()


async def test_a_second_model_as_data(hass: HomeAssistant, speaker: FakeSpeaker) -> None:
    result = await _add(hass, speaker.host, speaker.port)
    assert result["title"] == f"Test Speaker ({speaker.host})"
    assert result["data"][CONF_MODEL] == MODEL_NAME
    entry = result["result"]

    entities = _entities(hass, entry.entry_id)
    assert sorted(entities) == ["number.test_speaker_volume", "switch.test_speaker_mute"]
    volume = hass.states.get("number.test_speaker_volume")
    assert (volume.state, volume.name) == ("-20.0", "Test Speaker Volume")
    assert (volume.attributes["min"], volume.attributes["max"], volume.attributes["step"]) == (-60, 0, 1)
    assert entities["number.test_speaker_volume"].unique_id == f"{entry.entry_id}_volume"
    device = _device(hass, entry.entry_id)
    assert (device.name, device.model, device.model_id, device.manufacturer, device.sw_version) == (
        "Test Speaker",
        "Test Speaker",
        "test-speaker",
        "Starpoint Labs",
        "1.0",
    )

    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: "switch.test_speaker_mute"}, blocking=True)
    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: "number.test_speaker_volume", "value": -31}, blocking=True
    )
    assert "/dsp/set/mt:1" in speaker.requests and "/dsp/set/vol:-31.0" in speaker.requests
    assert hass.states.get("switch.test_speaker_mute").state == STATE_ON
    assert hass.states.get("number.test_speaker_volume").state == "-31.0"
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_the_second_model_is_data_only() -> None:
    tree = ast.parse((ROOT / "tests" / "second_model.py").read_text(encoding="utf-8"))
    imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert not [m for m in imported if m.startswith("homeassistant")]  # no entity, nothing of Home Assistant
    classes = [n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    assert classes == ["FakeSpeaker"]  # the test's fake device, not part of the entry


# --------------------------------------------------------------------------- reserved IDs
@pytest.mark.parametrize("fid", sorted(RESERVED))
def test_a_reserved_id_is_refused(fid: str) -> None:
    with pytest.raises(ValueError, match="reserved"):
        Model("x", "X", DspHttp(), functions={fid: {"min": 0.0}})
    with pytest.raises(ValueError, match="reserved"):
        DspHttp({fid: Key("x")})


def test_the_reserved_list() -> None:
    assert len(RESERVED) == 29  # the owner's list of 2026-12-09, less `source` (a function from 0.4.0)
    assert not RESERVED & set(FUNCTIONS)
    doc = (ROOT / "docs" / "interface.md").read_text(encoding="utf-8")
    section = doc[doc.index("## 8. Functions set down for later") :]
    for fid in RESERVED:
        assert f"`{fid}`" in section, fid


def test_an_entry_changes_only_what_it_may() -> None:
    with pytest.raises(ValueError, match="cannot be changed"):
        Model("x", "X", DspHttp(), functions={"volume": {"platform": "switch"}})
    with pytest.raises(ValueError, match="no function"):
        Model("x", "X", DspHttp(), functions={"loudness": {"min": 0.0}})


# --------------------------------------------------------------------------- no class for one product
def _shipped() -> list[Path]:
    return [p for p in COMPONENT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]


def test_no_shipped_entity_class_belongs_to_a_product() -> None:
    entity_classes = []
    for path in [p for p in _shipped() if p.suffix == ".py"]:
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                source = (ast.get_source_segment(text, node) or "").lower()
                if any(b.endswith("Entity") or b.endswith("Entity]") for b in bases):
                    entity_classes.append((path.name, node.name))
                    assert not any(w in node.name.lower() for w in ("preamp", "dsp", "speaker")), (path, node.name)
                    assert "preamp" not in source and "dsp-" not in source, (path, node.name)
    assert {p for p, _ in entity_classes} == {"entity.py"}
    assert all(n.startswith("Function") for _, n in entity_classes)


def test_the_dsp_preamp_entry_is_names_only() -> None:
    m = models.MODELS["dsp-preamp"]
    assert (m.display_name, m.protocol.name) == ("DSP Preamp", "dsp-http")
    # Its v13.40 names, and the source list of firmware 20.17 on (0.4.0; USB, 0.4.1): names only, no range or key
    changes = {fid: change for fid, change in m.functions.items() if fid != "source"}
    assert changes and all(set(change) == {"name"} for change in changes.values())
    assert m.functions["source"] == {"options": ("S/PDIF", "Network", "USB")}
    assert m.protocol.keys == DspHttp().keys  # the defaults are the DSP Preamp's keys


def test_the_registry_has_the_dsp_preamp_only() -> None:
    assert list(models.MODELS) == ["dsp-preamp"]


# --------------------------------------------------------------------------- the device's name
async def test_a_preamp_without_product_is_named_from_the_registry(hass: HomeAssistant, fake: FakePreamp) -> None:
    result = await _add(hass, fake.host, fake.port)
    device = _device(hass, result["result"].entry_id)
    assert (device.name, device.model, device.model_id) == ("DSP Preamp", "DSP Preamp", "dsp-preamp")
    assert device.serial_number is None and device.hw_version is None


async def test_a_preamp_with_product_and_device_id(hass: HomeAssistant, started) -> None:
    fake = await started(report_model=True, product="DSP Preamp")
    fake.state["id"] = "020000A1B2C3"
    result = await _add(hass, fake.host, fake.port)
    assert result["title"] == f"DSP Preamp ({fake.host})"
    device = _device(hass, result["result"].entry_id)
    assert (device.name, device.model, device.model_id) == ("DSP Preamp", "DSP Preamp", "dsp-preamp")
    assert device.serial_number == "020000A1B2C3" and device.hw_version is None
    assert hass.states.get("number.dsp_preamp_master_volume") is not None  # the entity IDs stay


class _NoDictAccess(dict):
    """A DeviceInfo that fails on any dict-style use after it is built (deprecated from Home Assistant 2026.12)."""

    def _fail(self, *args, **kwargs):
        raise AssertionError("DeviceInfo used as a dict")

    __getitem__ = __setitem__ = __delitem__ = __contains__ = get = update = setdefault = pop = _fail


@pytest.mark.parametrize("device_id", ["020000A1B2C3", ""])
async def test_device_info_is_built_with_keywords_only(
    hass: HomeAssistant, started, monkeypatch: pytest.MonkeyPatch, device_id: str
) -> None:
    """DeviceInfo in one call with keywords, as Home Assistant's documentation gives it for 2026.2 to 2026.12 and
    on: nothing read or set as a dict. The serial number only where the device reports an ID."""
    from custom_components.starpoint_labs import entity

    fake = await started(report_model=True, product="DSP Preamp")
    fake.state["id"] = device_id
    result = await _add(hass, fake.host, fake.port)
    coordinator = result["result"].runtime_data.coordinator
    monkeypatch.setattr(entity, "DeviceInfo", _NoDictAccess)
    info = entity.device_info(coordinator)
    expected = {
        "identifiers": {(DOMAIN, result["result"].entry_id)},
        "name": "DSP Preamp",
        "manufacturer": "Starpoint Labs",
        "model": "DSP Preamp",
        "model_id": "dsp-preamp",
        "sw_version": fake.state["fr"],
        "configuration_url": f"http://{fake.host}:{fake.port}/",
    }
    if device_id:
        expected["serial_number"] = device_id
    assert dict(info.items()) == expected


async def test_the_device_s_product_name_wins(hass: HomeAssistant, started) -> None:
    fake = await started(report_model=True, product="DSP Preamp Pro")
    result = await _add(hass, fake.host, fake.port)
    assert result["title"] == f"DSP Preamp Pro ({fake.host})"
    device = _device(hass, result["result"].entry_id)
    assert (device.name, device.model, device.model_id) == ("DSP Preamp Pro", "DSP Preamp Pro", "dsp-preamp")
    assert hass.states.get("number.dsp_preamp_pro_master_volume").name == "DSP Preamp Pro Master Volume"


async def test_a_name_the_user_gave_is_kept(hass: HomeAssistant, started) -> None:
    fake = await started(report_model=True, product="DSP Preamp")
    result = await _add(hass, fake.host, fake.port)
    entry = result["result"]
    registry = dr.async_get(hass)
    registry.async_update_device(_device(hass, entry.entry_id).id, name_by_user="Living Room")
    fake.state["product"] = "DSP Preamp Mk2"  # a firmware update renames the product
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    device = _device(hass, entry.entry_id)
    assert device.name_by_user == "Living Room"
    assert device.model == "DSP Preamp Mk2"


async def test_the_device_id_stays_out_of_the_diagnostics(hass: HomeAssistant, started) -> None:
    from custom_components.starpoint_labs.diagnostics import async_get_config_entry_diagnostics

    fake = await started(report_model=True, product="DSP Preamp")
    fake.state["id"] = "020000A1B2C3"
    result = await _add(hass, fake.host, fake.port)
    diag = await async_get_config_entry_diagnostics(hass, result["result"])
    assert "020000A1B2C3" not in json.dumps(diag) and "020000a1b2c3" not in json.dumps(diag)


async def test_an_entry_set_up_by_hand_keeps_its_protocol(hass: HomeAssistant, fake: FakePreamp) -> None:
    e = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: fake.host, CONF_PORT: fake.port, CONF_MODEL: "dsp-preamp", CONF_PROTOCOL: "dsp-http"},
    )
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert e.runtime_data.model is models.MODELS["dsp-preamp"]


# --------------------------------------------------------------------------- the shipped folder
def test_no_dsp_addresses_outside_the_protocol_module() -> None:
    hits = [p for p in _shipped() if p.suffix == ".py" and "/dsp/" in p.read_text(encoding="utf-8")]
    assert hits == [COMPONENT / "protocols" / "dsp_http.py"]


def test_the_old_domain_is_gone() -> None:
    for p in _shipped():
        if p.suffix in (".py", ".json"):
            text = p.read_text(encoding="utf-8")
            assert '"dsp_preamp"' not in text and "'dsp_preamp'" not in text, p
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "starpoint_labs" and manifest["name"] == "Starpoint Labs"


def test_discovery_matches_both_services() -> None:
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["zeroconf"] == [
        {"type": "_http._tcp.local.", "name": "dsp preamp*"},
        {"type": "_starpoint-labs._tcp.local."},
    ]


async def test_an_api_too_new_after_a_firmware_update(hass: HomeAssistant, entry, fake: FakePreamp) -> None:
    """While running: the entities go unavailable; the next set-up refuses with the update text."""
    from homeassistant.config_entries import ConfigEntryState

    from tests.conftest import tick

    fake.state.update(model="dsp-preamp", api=2)
    fake.external_change()
    await tick(hass)
    assert hass.states.get("number.dsp_preamp_master_volume").state == "unavailable"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "needs a newer version of the integration" in (entry.reason or "")
