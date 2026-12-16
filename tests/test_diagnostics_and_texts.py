"""Diagnostics carry the last replies with nothing private; the texts are complete; the version is in one place."""

from __future__ import annotations

import json
import re
from pathlib import Path

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs.diagnostics import async_get_config_entry_diagnostics
from custom_components.starpoint_labs.functions import FUNCTIONS
from custom_components.starpoint_labs.models import MODELS
from tests.fake_preamp import FakePreamp

COMPONENT = Path(__file__).parents[1] / "custom_components" / "starpoint_labs"


async def test_diagnostics(hass: HomeAssistant, entry: MockConfigEntry, fake: FakePreamp) -> None:
    fake.state["id"] = "020000A1B2C3"
    fake.external_change()  # r changes: the state is read again, with the ID in it
    await entry.runtime_data.coordinator.async_refresh()
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"]["host"] == "**REDACTED**"
    assert diag["entry"]["unique_id"] == "**REDACTED**"
    assert diag["last_state"]["id"] == "**REDACTED**"
    assert diag["last_state"]["fr"] == "20.04"
    assert diag["last_status"]["s"] == "No signal"
    assert diag["push"]["interval_s"] == 3.0
    assert diag["push"]["by"] == "polling" and diag["push"]["push_offered"] is False  # 20.04: no push
    text = json.dumps(diag)
    assert "020000A1B2C3" not in text and "020000a1b2c3" not in text
    assert fake.host not in text


def test_strings_and_english_are_the_same() -> None:
    strings = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((COMPONENT / "translations" / "en.json").read_text(encoding="utf-8"))
    assert strings == en


def test_every_translation_key_in_code_has_a_text() -> None:
    strings = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
    entity_keys = {k for platform in strings["entity"].values() for k in platform}
    # Every function's name, as the defaults and as each model of the registry shows it, has a text of its
    # entity type; a numbered one's text has the item's number in it, and only a numbered one's
    shown = list(FUNCTIONS.values()) + [f for m in MODELS.values() for f in m.shown.values()]
    for f in shown:
        text = strings["entity"][f.platform][f.name]["name"]
        assert ("{n}" in text) == f.numbered, f
        texts = strings["entity"][f.platform][f.name]
        if f.platform == "sensor" and f.options:
            # a sensor's fixed states: a text for each, and one for the attribute with the device's reason
            assert set(texts["state"]) == set(f.options), f
            assert set(texts.get("state_attributes", {})) == ({f.reason} if f.reason else set()), f
        else:
            # hassfest takes only lowercase state keys: a select's fixed options ("A", "B") are shown as they are
            assert "state" not in texts, f
    assert entity_keys == {f.name for f in shown}  # no text for a function that is not there
    code = "".join(p.read_text(encoding="utf-8") for p in COMPONENT.rglob("*.py"))
    for key in re.findall(r'translation_key="([a-z_]+)"', code):
        assert key in strings["exceptions"] or key in strings["issues"], key
    icons = json.loads((COMPONENT / "icons.json").read_text(encoding="utf-8"))
    icon_keys = {k for platform in icons["entity"].values() for k in platform}
    assert icon_keys <= entity_keys


REPO = "https://github.com/starpointLabs/starpoint-labs-ha"


def test_manifest() -> None:
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "starpoint_labs"
    assert manifest["name"] == "Starpoint Labs"
    assert manifest["version"] == "0.4.2"
    assert manifest["config_flow"] is True
    assert manifest["iot_class"] == "local_push"  # waits on the device; polls only as the fallback
    assert manifest["documentation"] == REPO
    assert manifest["issue_tracker"] == f"{REPO}/issues"
    assert manifest["codeowners"] == ["@starpointLabs"]
    assert manifest["categories"] == ["media_entertainment.speakers_audio"]
    # hassfest's order: domain, name, then the rest alphabetically
    keys = list(manifest)
    assert keys[:2] == ["domain", "name"] and keys[2:] == sorted(keys[2:])
    # The version is written in the manifest only
    others = [p for p in COMPONENT.rglob("*") if p.is_file() and p.name != "manifest.json"]
    others.append(COMPONENT.parents[1] / "hacs.json")
    assert not [p for p in others if manifest["version"] in p.read_text(encoding="utf-8", errors="ignore")]


def test_hacs_json_and_brand_images() -> None:
    from PIL import Image

    hacs = json.loads((COMPONENT.parents[1] / "hacs.json").read_text(encoding="utf-8"))
    assert hacs == {"name": "Starpoint Labs", "homeassistant": "2026.2.3"}
    for name, side in (("icon", 256), ("icon@2x", 512), ("dark_icon", 256), ("dark_icon@2x", 512)):
        with Image.open(COMPONENT / "brand" / f"{name}.png") as img:
            assert img.format == "PNG" and img.size == (side, side) and img.mode == "RGBA", name
            assert img.getchannel("A").getbbox() == (0, 0, side, side), name  # the mark fills the square
    # The wide logo: trimmed, in its own proportions (wider than high), its shortest side 128 to 256 and twice that
    for name, low, high in (
        ("logo", 128, 256),
        ("logo@2x", 256, 512),
        ("dark_logo", 128, 256),
        ("dark_logo@2x", 256, 512),
    ):
        with Image.open(COMPONENT / "brand" / f"{name}.png") as img:
            assert img.format == "PNG" and img.mode == "RGBA", name
            assert img.width > img.height and low <= img.height <= high, name
            assert img.getchannel("A").getbbox() == (0, 0, *img.size), name  # trimmed
