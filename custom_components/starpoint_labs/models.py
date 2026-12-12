"""The model registry: the products the integration knows by name, each an entry of data, no code.

An entry gives the model's display name, its protocol set up with its keys (only where they differ from the
protocol's defaults), and, per function, what it shows differently from the function's defaults (``functions``:
its name, range, step, unit, category). A product on the default keys and names needs no entry at all: a model
the registry does not have is served with the defaults when its protocol and interface version are known.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .device import DeviceProtocol
from .functions import Function, customise
from .protocols import PROTOCOLS, dsp_http


@dataclass(frozen=True)
class Model:
    name: str  # as the device reports it: "dsp-preamp"
    display_name: str  # shown when the device reports no product name of its own
    protocol: DeviceProtocol
    functions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # function -> fields it changes

    def __post_init__(self) -> None:
        object.__setattr__(self, "_shown", customise(self.functions, self.name))

    @property
    def shown(self) -> dict[str, Function]:
        """Every function as this model shows it."""
        return self._shown  # type: ignore[attr-defined]


MODELS: dict[str, Model] = {
    m.name: m
    for m in (
        # The DSP Preamp: the default keys, and the names its earlier ESPHome firmware (v13.40) gave.
        Model(
            name="dsp-preamp",
            display_name="DSP Preamp",
            protocol=dsp_http.DspHttp(),
            functions={
                "volume": {"name": "master_volume"},
                "group_trim": {"name": "output_group_trim"},
                "group_mute": {"name": "output_group_mute"},
                "group_name": {"name": "output_group_name"},
                "mode": {"name": "output_group_mode"},
                "mode_name": {"name": "output_group_mode_name"},
                "input_signal": {"name": "spdif_locked"},
                "input_format": {"name": "spdif_input_sample_rate"},
                # Firmware 20.17 on (v13.40 had neither entity): the DSP's sources, by src.s. "USB" (20.37 on) is
                # offered only where the state reports the USB part (the protocol's offered_with)
                "source": {"options": ("S/PDIF", "Network", "USB")},
                "player": {"name": "network_player"},
                "usb_format": {"name": "usb_input_sample_rate"},
            },
        ),
    )
}


def resolve(model: str | None, protocol: str | None) -> Model | None:
    """The registry's entry for a model, or, for a model it does not have, the protocol's defaults under the
    model's reported name. None when neither (no model, or a protocol this version does not have)."""
    if not model:
        return None
    if model in MODELS:
        return MODELS[model]
    info = PROTOCOLS.get(protocol or "")
    if info is None:
        return None
    return Model(name=model, display_name=model, protocol=info.generic)
