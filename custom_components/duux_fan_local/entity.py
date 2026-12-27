"""Base entity for the Duux Fan Local integration."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER, MODELS
from .devices import DEVICE_PROFILES
from .mqtt import DuuxMqttClient


def get_entity_setup_context(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    section: str,
) -> tuple[DuuxMqttClient, str, str, str, dict[str, Any]] | None:
    """Extract client, device metadata, and profile for a platform setup."""
    client: DuuxMqttClient = hass.data[DOMAIN][config_entry.entry_id]
    device_id = config_entry.data["device_id"]
    base_name = config_entry.data["name"]
    model = config_entry.data.get("model", "whisper_flex_2")

    profile = DEVICE_PROFILES.get(model)
    if not profile or section not in profile:
        return None

    return client, device_id, base_name, model, profile


class DuuxEntity(Entity):
    """Common base entity for all Duux entities."""

    _attr_should_poll = False

    def __init__(
        self,
        client: DuuxMqttClient,
        device_id: str,
        base_name: str,
        model: str,
    ) -> None:
        """Initialize the base entity."""
        self._client = client
        self._device_id = device_id
        self._name = base_name
        self._model = model

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information for grouping in Home Assistant."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=self._name,
            manufacturer=MANUFACTURER,
            model=MODELS.get(self._model, self._model),
            connections={(CONNECTION_NETWORK_MAC, self._device_id)},
        )

    @property
    def available(self) -> bool:
        """Return True if the broker is connected and the device is reporting."""
        return bool(getattr(self._client, "available", True))

    async def _async_publish(self, payload: str) -> None:
        """Publish a command to the MQTT command topic."""
        await self.hass.async_add_executor_job(self._client.publish, payload)

    @callback
    def _update_state(self, device_data: dict[str, Any]) -> None:
        """Update entity state from parsed MQTT data."""
        raise NotImplementedError

    @callback
    def _handle_availability_change(self, _is_available: bool) -> None:
        """Handle broker connection and device availability changes."""
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Register MQTT callbacks when entity is added to Home Assistant."""
        self._client.register_callback(self._update_state)
        self._client.register_availability_callback(self._handle_availability_change)

    async def async_will_remove_from_hass(self) -> None:
        """Unregister MQTT callbacks when entity is removed."""
        self._client.unregister_callback(self._update_state)
        self._client.unregister_availability_callback(self._handle_availability_change)
