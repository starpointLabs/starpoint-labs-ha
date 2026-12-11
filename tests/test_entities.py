"""The 21 entities against the fake preamp: values from the recorded state, the commands they send,
unavailable and back, refused commands, a preamp that is shut down, and how seldom the state is read."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs.const import DOMAIN
from tests.conftest import tick
from tests.fake_preamp import CORE_NOT_STARTED, FakePreamp

P = "dsp_preamp"

# The DSP Preamp as 0.1.0 showed it, written out by hand from 0.1.0 (its
# strings.json, icons.json and entity classes), not computed from the new code.
# entity id: (friendly name, state from board 1's recorded state and poll, icon, category)
EXPECTED = {
    f"number.{P}_master_volume": ("DSP Preamp Master Volume", "-30.0", "mdi:volume-high", None),
    f"number.{P}_output_group_1_trim": ("DSP Preamp Output Group 1 Trim", "0.0", "mdi:tune-vertical", None),
    f"number.{P}_output_group_2_trim": ("DSP Preamp Output Group 2 Trim", "0.0", "mdi:tune-vertical", None),
    f"number.{P}_output_group_3_trim": ("DSP Preamp Output Group 3 Trim", "0.0", "mdi:tune-vertical", None),
    f"number.{P}_output_group_4_trim": ("DSP Preamp Output Group 4 Trim", "0.0", "mdi:tune-vertical", None),
    f"switch.{P}_standby": ("DSP Preamp Standby", STATE_OFF, "mdi:power-standby", None),
    f"switch.{P}_shutdown": ("DSP Preamp Shutdown", STATE_OFF, "mdi:power", None),
    f"switch.{P}_mute": ("DSP Preamp Mute", STATE_OFF, "mdi:volume-off", None),
    f"switch.{P}_output_group_1_mute": ("DSP Preamp Output Group 1 Mute", STATE_OFF, "mdi:speaker-off", None),
    f"switch.{P}_output_group_2_mute": ("DSP Preamp Output Group 2 Mute", STATE_OFF, "mdi:speaker-off", None),
    f"switch.{P}_output_group_3_mute": ("DSP Preamp Output Group 3 Mute", STATE_OFF, "mdi:speaker-off", None),
    f"switch.{P}_output_group_4_mute": ("DSP Preamp Output Group 4 Mute", STATE_OFF, "mdi:speaker-off", None),
    f"select.{P}_preset": ("DSP Preamp Preset", "A", "mdi:alpha-a-box-outline", None),
    f"select.{P}_output_group_mode": ("DSP Preamp Output Group Mode", STATE_UNKNOWN, "mdi:playlist-music", None),
    f"sensor.{P}_spdif_input_sample_rate": ("DSP Preamp SPDIF Input Sample Rate", "No signal", "mdi:waveform", None),
    f"sensor.{P}_output_group_mode_name": ("DSP Preamp Output Group Mode Name", "None", "mdi:label-outline", None),
    f"sensor.{P}_output_group_1_name": ("DSP Preamp Output Group 1 Name", "GROUP 1", "mdi:label-outline", "diagnostic"),
    f"sensor.{P}_output_group_2_name": ("DSP Preamp Output Group 2 Name", "GROUP 2", "mdi:label-outline", "diagnostic"),
    f"sensor.{P}_output_group_3_name": ("DSP Preamp Output Group 3 Name", "GROUP 3", "mdi:label-outline", "diagnostic"),
    f"sensor.{P}_output_group_4_name": ("DSP Preamp Output Group 4 Name", "GROUP 4", "mdi:label-outline", "diagnostic"),
    f"binary_sensor.{P}_spdif_locked": ("DSP Preamp SPDIF Locked", STATE_OFF, None, None),
}

# The unique IDs (docs/interface.md, section 1): <entry id>_<function>, <entry id>_<function>_<n>. Written out;
# they never change.
UNIQUE = {
    f"number.{P}_master_volume": "volume",
    f"number.{P}_output_group_1_trim": "group_trim_1",
    f"number.{P}_output_group_2_trim": "group_trim_2",
    f"number.{P}_output_group_3_trim": "group_trim_3",
    f"number.{P}_output_group_4_trim": "group_trim_4",
    f"switch.{P}_standby": "standby",
    f"switch.{P}_shutdown": "shutdown",
    f"switch.{P}_mute": "mute",
    f"switch.{P}_output_group_1_mute": "group_mute_1",
    f"switch.{P}_output_group_2_mute": "group_mute_2",
    f"switch.{P}_output_group_3_mute": "group_mute_3",
    f"switch.{P}_output_group_4_mute": "group_mute_4",
    f"select.{P}_preset": "preset",
    f"select.{P}_output_group_mode": "mode",
    f"sensor.{P}_spdif_input_sample_rate": "input_format",
    f"sensor.{P}_output_group_mode_name": "mode_name",
    f"sensor.{P}_output_group_1_name": "group_name_1",
    f"sensor.{P}_output_group_2_name": "group_name_2",
    f"sensor.{P}_output_group_3_name": "group_name_3",
    f"sensor.{P}_output_group_4_name": "group_name_4",
    f"binary_sensor.{P}_spdif_locked": "input_signal",
}

ICONS = json.loads((Path(__file__).parents[1] / "custom_components/starpoint_labs/icons.json").read_text("utf-8"))


async def test_the_21_entities_as_0_1_0_showed_them(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    mine = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert sorted(e.entity_id for e in mine) == sorted(EXPECTED)
    for entity_id, (name, value, icon, category) in EXPECTED.items():
        st = hass.states.get(entity_id)
        assert st is not None, entity_id
        assert st.name == name, entity_id
        assert st.state == value, entity_id
        e = registry.async_get(entity_id)
        assert e.entity_category == category, entity_id
        shown = ICONS["entity"].get(e.domain, {}).get(e.translation_key, {}).get("default")
        assert shown == icon, entity_id
        assert e.device_class is None and e.original_device_class is None, entity_id


async def test_the_unique_ids(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    for entity_id, suffix in UNIQUE.items():
        assert registry.async_get(entity_id).unique_id == f"{entry.entry_id}_{suffix}", entity_id
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == len(UNIQUE)


async def test_ranges_units_options(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    mv = hass.states.get(f"number.{P}_master_volume").attributes
    assert (mv["min"], mv["max"], mv["step"], mv["mode"], mv["unit_of_measurement"]) == (-80, 24, 0.5, "slider", "dB")
    for g in range(1, 5):
        tr = hass.states.get(f"number.{P}_output_group_{g}_trim").attributes
        assert (tr["min"], tr["max"], tr["step"], tr["mode"], tr["unit_of_measurement"]) == (
            -20,
            6,
            0.5,
            "slider",
            "dB",
        )
    assert hass.states.get(f"select.{P}_preset").attributes["options"] == ["A", "B"]
    assert hass.states.get(f"select.{P}_output_group_mode").attributes["options"] == [
        "Mode 1",
        "Mode 2",
        "Mode 3",
        "Mode 4",
    ]
    for entity_id in EXPECTED:
        if entity_id.startswith(("switch.", "select.", "binary_sensor.")) or "_name" in entity_id:
            assert "unit_of_measurement" not in hass.states.get(entity_id).attributes, entity_id


def _device(hass: HomeAssistant, entry_id: str) -> dr.DeviceEntry | None:
    """The entry's device, found by the entry (async_get_device is deprecated from 2026.10)."""
    devices = [
        d
        for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
        if (DOMAIN, entry_id) in d.identifiers
    ]
    assert len(devices) <= 1
    return devices[0] if devices else None


async def test_device(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    device = _device(hass, entry.entry_id)
    assert device is not None
    assert device.name == "DSP Preamp"
    assert device.manufacturer == "Starpoint Labs"
    assert device.sw_version == "20.04"
    assert device.configuration_url == f"http://{fake.host}:{fake.port}/"


async def _call(hass: HomeAssistant, domain: str, service: str, entity_id: str, **data) -> None:
    await hass.services.async_call(domain, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("domain", "service", "entity", "data", "path", "after"),
    [
        ("number", "set_value", "number.dsp_preamp_master_volume", {"value": -41.5}, "master:-41.50", "-41.5"),
        ("number", "set_value", "number.dsp_preamp_output_group_1_trim", {"value": -2.5}, "o1.t:-2.5", "-2.5"),
        ("number", "set_value", "number.dsp_preamp_output_group_4_trim", {"value": 6}, "o4.t:6.0", "6.0"),
        ("switch", "turn_on", "switch.dsp_preamp_mute", {}, "mute:1", STATE_ON),
        ("switch", "turn_on", "switch.dsp_preamp_standby", {}, "standby:1", STATE_ON),
        ("switch", "turn_on", "switch.dsp_preamp_shutdown", {}, "shutdown:1", STATE_ON),
        ("switch", "turn_on", "switch.dsp_preamp_output_group_2_mute", {}, "o2.m:1", STATE_ON),
        ("switch", "turn_on", "switch.dsp_preamp_output_group_3_mute", {}, "o3.m:1", STATE_ON),
        ("select", "select_option", "select.dsp_preamp_preset", {"option": "B"}, "preset:1", "B"),
        ("select", "select_option", "select.dsp_preamp_output_group_mode", {"option": "Mode 3"}, "md.r:3", "Mode 3"),
    ],
)
async def test_every_command(
    hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp, domain, service, entity, data, path, after
) -> None:
    await _call(hass, domain, service, entity, **data)
    assert f"/dsp/set/{path}" in fake.requests
    # Truth: what the preamp reports, read straight after the command
    assert hass.states.get(entity).state == after


async def test_switches_off_again(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    for name, key in (("mute", "mute"), ("standby", "standby"), ("output_group_1_mute", "o1.m")):
        await _call(hass, "switch", "turn_on", f"switch.{P}_{name}")
        assert hass.states.get(f"switch.{P}_{name}").state == STATE_ON
        await _call(hass, "switch", "turn_off", f"switch.{P}_{name}")
        assert f"/dsp/set/{key}:0" in fake.requests
        assert hass.states.get(f"switch.{P}_{name}").state == STATE_OFF


async def test_mode_name_follows_the_recalled_mode(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await _call(hass, "select", "select_option", f"select.{P}_output_group_mode", option="Mode 2")
    assert hass.states.get(f"sensor.{P}_output_group_mode_name").state == "MODE 2"


async def test_master_above_the_max_gain_snaps_back(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    # Board 1's max master gain is 0 dB: the preamp keeps 0, and the entity shows 0, not +6
    await _call(hass, "number", "set_value", f"number.{P}_master_volume", value=6)
    assert hass.states.get(f"number.{P}_master_volume").state == "0.0"


async def test_power_commands_wait_for_the_main_loop(
    hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp
) -> None:
    fake.power_delay = 0.3  # the preamp's loop carries standby out a moment after the command
    await _call(hass, "switch", "turn_on", f"switch.{P}_standby")
    assert hass.states.get(f"switch.{P}_standby").state == STATE_ON


async def test_unavailable_and_back(
    hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp, caplog: pytest.LogCaptureFixture
) -> None:
    await fake.go_away()
    await tick(hass)
    for entity_id in EXPECTED:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id
    await tick(hass)
    await tick(hass)
    mine = [r for r in caplog.records if r.name.startswith("custom_components.starpoint_labs")]
    errors = [r for r in mine if r.levelname in ("ERROR", "WARNING")]
    # One line when it goes, none for each failed poll after
    assert [r.getMessage() for r in errors] == [
        "Error fetching starpoint_labs 127.0.0.1 data: "
        "The DSP Preamp does not answer. It may be restarting or powered off"
    ]
    await fake.come_back()
    await tick(hass)
    for entity_id, (_name, value, _icon, _category) in EXPECTED.items():
        assert hass.states.get(entity_id).state == value, entity_id
    assert any("data recovered" in r.getMessage() for r in caplog.records if r.levelname == "INFO")


async def test_core_not_started_is_unavailable(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    fake.mode = CORE_NOT_STARTED
    await tick(hass)
    assert hass.states.get(f"number.{P}_master_volume").state == STATE_UNAVAILABLE


async def test_a_refused_command(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    fake.refuse_all_sets = True
    with pytest.raises(HomeAssistantError) as exc:
        await _call(hass, "switch", "turn_on", f"switch.{P}_mute")
    assert exc.value.translation_key == "refused"
    assert "refused the command (bad)" in str(exc.value)
    assert hass.states.get(f"switch.{P}_mute").state == STATE_OFF


async def test_a_command_while_offline(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    await fake.go_away()
    with pytest.raises(HomeAssistantError) as exc:
        await _call(hass, "switch", "turn_on", f"switch.{P}_mute")
    assert exc.value.translation_key == "offline"


async def test_shut_down(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    await _call(hass, "switch", "turn_on", f"switch.{P}_shutdown")
    assert hass.states.get(f"switch.{P}_shutdown").state == STATE_ON
    # As v13.40: Standby shows off while shut down, and every other entity stays with its last values
    assert hass.states.get(f"switch.{P}_standby").state == STATE_OFF
    assert hass.states.get(f"number.{P}_master_volume").state == "-30.0"
    # Commands are refused with a readable error, and nothing changes
    with pytest.raises(HomeAssistantError) as exc:
        await _call(hass, "number", "set_value", f"number.{P}_master_volume", value=-20)
    assert exc.value.translation_key == "shut_down"
    assert "Switch Shutdown off" in str(exc.value)
    with pytest.raises(HomeAssistantError):
        await _call(hass, "switch", "turn_off", f"switch.{P}_standby")
    assert hass.states.get(f"number.{P}_master_volume").state == "-30.0"
    # The Shutdown switch stays usable: off powers the preamp on
    await _call(hass, "switch", "turn_off", f"switch.{P}_shutdown")
    assert hass.states.get(f"switch.{P}_shutdown").state == STATE_OFF
    await _call(hass, "number", "set_value", f"number.{P}_master_volume", value=-20)
    assert hass.states.get(f"number.{P}_master_volume").state == "-20.0"


async def test_spdif_comes_from_the_poll_alone(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    states_before = fake.requests.count("/dsp/state")
    fake.set_spdif(True, "48 kHz · 24-bit")
    await tick(hass)
    assert hass.states.get(f"binary_sensor.{P}_spdif_locked").state == STATE_ON
    assert hass.states.get(f"sensor.{P}_spdif_input_sample_rate").state == "48 kHz · 24-bit"
    assert fake.requests.count("/dsp/state") == states_before  # r did not change: no full state


async def test_the_state_is_read_only_when_r_changes(
    hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp
) -> None:
    assert fake.requests == ["/dsp/poll/9", "/dsp/state"]  # the first refresh
    for _ in range(5):
        await tick(hass)
    assert fake.requests.count("/dsp/state") == 1
    assert fake.requests.count("/dsp/poll/9") == 6
    fake.external_change(mv=-12.5)  # a change from the page or the front panel
    await tick(hass)
    assert fake.requests.count("/dsp/state") == 2
    assert hass.states.get(f"number.{P}_master_volume").state == "-12.5"
    # Only the status page and the state: never a page that keeps meters running
    assert set(fake.requests) <= {"/dsp/poll/9", "/dsp/state"}
    assert fake.max_in_flight == 1


async def test_standby_from_elsewhere_is_seen(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    fake.external_change(sb=1)  # the front panel or the remote put it in standby
    await tick(hass)
    assert hass.states.get(f"switch.{P}_standby").state == STATE_ON


async def test_firmware_update_updates_the_device(
    hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp
) -> None:
    fake.external_change(fr="20.05")
    await tick(hass)
    device = _device(hass, entry.entry_id)
    assert device.sw_version == "20.05"


async def test_unload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(f"number.{P}_master_volume").state == STATE_UNAVAILABLE
