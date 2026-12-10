"""Add a Starpoint Labs device from the user interface, or from its mDNS announcement.

The device is asked what it is. Accepted: a model of the registry; or a model the registry does not have that
reports its model and interface version (``api``) itself, through a protocol this version has. Refused, with
"update the integration": an ``api`` newer than this version knows (for any model), an unknown model without
``api``, a protocol this version does not have. The entry stores the model and the protocol.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import CONF_MODEL, CONF_PROTOCOL, DEFAULT_HOST, DEFAULT_PORT, DOMAIN
from .coordinator import DeviceData
from .device import (
    DeviceBadReplyError,
    DeviceBusyError,
    DeviceError,
    DeviceIdentity,
    DeviceOfflineError,
    DeviceUnsupportedError,
)
from .models import MODELS, Model, resolve
from .protocols import PROTOCOLS

_LOGGER = logging.getLogger(__name__)


def _unique_id(data: DeviceData, host: str, port: int) -> str:
    """The device's ID when it has one; until then the host as entered (docs/interface.md 4)."""
    if data.state.device_id:
        return data.state.device_id.lower()
    host = host.strip().lower().rstrip(".")
    return host if port == DEFAULT_PORT else f"{host}:{port}"


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


async def _addresses(host: str, port: int) -> set[tuple[str, int]]:
    """Where a host name or address leads, to tell whether two entries are the same device."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return set()
    return {(str(info[4][0]), port) for info in infos}


def _check(identity: DeviceIdentity, protocol: str) -> Model:
    """The model to serve this device with, or DeviceUnsupportedError (section 4 of the module's rules)."""
    shown = identity.product or identity.model
    if identity.api is not None and identity.api > PROTOCOLS[protocol].api:
        raise DeviceUnsupportedError(shown, f"interface version {identity.api} is newer than this version knows")
    if identity.model not in MODELS and (not identity.reported or identity.api is None):
        raise DeviceUnsupportedError(shown, f"unknown model {identity.model!r} reports no interface version")
    model = resolve(identity.model, protocol)
    if model is None:
        raise DeviceUnsupportedError(shown, f"no protocol {protocol!r}")
    return model


class StarpointConfigFlow(ConfigFlow, domain=DOMAIN):
    """The config flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._port: int = DEFAULT_PORT
        self._name: str | None = None
        self._found: tuple[Model, str, DeviceData] | None = None

    async def _probe(self, host: str, port: int, protocols: list[str] | None = None) -> tuple[Model, str, DeviceData]:
        """Ask the device what it is, then read its state and status as its model's: both must be read.

        Each protocol in turn (one today); the first that recognises a device decides.
        """
        session = async_get_clientsession(self.hass)
        found: tuple[str, DeviceIdentity] | None = None
        first_error: DeviceError | None = None
        for name in protocols or list(PROTOCOLS):
            try:
                found = (name, await PROTOCOLS[name].identify(host, port, session))
                break
            except DeviceError as err:
                first_error = first_error or err
        if found is None:
            raise first_error or DeviceBadReplyError(f"{host}: no protocol recognises it")
        protocol, identity = found
        model = _check(identity, protocol)
        device = model.protocol.connect(host, port, session)
        state = await device.read_state()
        status = await device.read_status()
        return model, protocol, DeviceData.of(state, status)

    async def _same_device_configured(self, host: str, port: int, found: tuple[Model, str, DeviceData]) -> bool:
        """Whether an entry leads to the same address. Not an entry with a device ID other than this device's:
        that is another unit, even where the two share a name (docs/interface.md, section 4)."""
        mine = await _addresses(host, port)
        if not mine:
            return False
        model, _protocol, data = found
        device_id = data.state.device_id.lower()
        for entry in self._async_current_entries(include_ignore=False):
            other = (entry.unique_id or "").lower()
            if device_id and other != device_id and model.protocol.is_device_id(other):
                continue
            theirs = await _addresses(entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT))
            if mine & theirs:
                return True
        return False

    def _entry(self, found: tuple[Model, str, DeviceData], label: str, host: str, port: int) -> ConfigFlowResult:
        model, protocol, data = found
        return self.async_create_entry(
            title=f"{data.product or model.display_name} ({label})",
            data={CONF_HOST: host, CONF_PORT: port, CONF_MODEL: model.name, CONF_PROTOCOL: protocol},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"model": ""}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input.get(CONF_PORT, DEFAULT_PORT)
            try:
                found = await self._probe(host, port)
            except DeviceUnsupportedError as err:
                errors["base"] = "unsupported"
                placeholders["model"] = err.model
            except DeviceOfflineError:
                errors["base"] = "cannot_connect"
            except DeviceBusyError:
                errors["base"] = "busy"
            except DeviceError:
                errors["base"] = "not_a_device"
            else:
                await self.async_set_unique_id(_unique_id(found[2], host, port))
                self._abort_if_unique_id_configured()
                if await self._same_device_configured(host, port, found):
                    return self.async_abort(reason="already_configured")
                return self._entry(found, host, host, port)
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=DEFAULT_HOST): str,
                vol.Optional(CONF_PORT, default=DEFAULT_PORT): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
            }
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors, description_placeholders=placeholders
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Two announcements lead here (manifest.json):

        - ``_http._tcp`` with the instance name "DSP Preamp": every DSP Preamp firmware 20.xx. Up to 20.05 it
          carries no TXT records, so the device's state or its host name decides the unique ID.
        - ``_starpoint-labs._tcp``, from DSP Preamp firmware 20.06 (seen on 20.08), with TXT records ``model``,
          ``product``, ``id``, ``fr``, ``proto``, ``api``; the same records are on ``_http._tcp`` from 20.06.

        The TXT records go through the same rules as the device's own answer, before anything is asked of it:
        a ``proto`` this version does not have, an ``api`` newer than it knows, an unknown ``model`` without
        ``api`` are refused; with an ``id`` the device is recognised without a request.
        """
        props = {str(k).lower(): str(v) for k, v in (discovery_info.properties or {}).items() if v is not None}
        address = str(discovery_info.ip_address)
        port = discovery_info.port or DEFAULT_PORT
        name = (discovery_info.hostname or "").rstrip(".") or address
        proto, model_name, txt_id = props.get("proto"), props.get("model"), props.get("id", "").strip()
        shown = props.get("product") or model_name or proto or name
        if proto and proto not in PROTOCOLS:
            return self.async_abort(reason="unsupported", description_placeholders={"model": shown})
        api_text = props.get("api")
        try:
            api = int(api_text) if api_text else None
        except ValueError:
            return self.async_abort(reason="not_a_device")
        if api is not None and api > PROTOCOLS[proto or next(iter(PROTOCOLS))].api:
            return self.async_abort(reason="unsupported", description_placeholders={"model": shown})
        if model_name and model_name not in MODELS and api is None:
            return self.async_abort(reason="unsupported", description_placeholders={"model": shown})
        if txt_id:
            await self.async_set_unique_id(txt_id.lower())
            self._update_ip_of_configured(address)
            self._abort_if_unique_id_configured()
        try:
            found = await self._probe(address, port, [proto] if proto else None)
        except DeviceUnsupportedError as err:
            return self.async_abort(reason="unsupported", description_placeholders={"model": err.model})
        except DeviceError:
            return self.async_abort(reason="not_a_device")
        if not txt_id:
            await self.async_set_unique_id(_unique_id(found[2], name, port))
            self._update_ip_of_configured(address)
            self._abort_if_unique_id_configured()
        if await self._same_device_configured(address, port, found):
            return self.async_abort(reason="already_configured")
        self._host, self._port, self._name, self._found = address, port, name, found
        self.context["title_placeholders"] = {"name": f"{self._shown()} ({name})"}
        return await self.async_step_zeroconf_confirm()

    def _shown(self) -> str:
        assert self._found is not None
        model, _protocol, data = self._found
        return data.product or model.display_name

    def _update_ip_of_configured(self, address: str) -> None:
        """An entry for this device that was set up by address follows the device to its new address."""
        for entry in self._async_current_entries(include_ignore=False):
            host = entry.data.get(CONF_HOST, "")
            if entry.unique_id == self.unique_id and _is_ip(host) and host != address:
                self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_HOST: address})
                self.hass.config_entries.async_schedule_reload(entry.entry_id)

    async def async_step_zeroconf_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._host is not None and self._found is not None and self._name is not None
        if user_input is not None:
            return self._entry(self._found, self._name, self._host, self._port)
        self._set_confirm_only()
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "model": self._shown(),
                "name": self._name,
                "host": self._host,
                "firmware": self._found[2].state.firmware,
            },
        )
