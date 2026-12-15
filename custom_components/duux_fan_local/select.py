"""
Select platform for the Duux Fan Local integration.
Dynamically creates SelectEntities (e.g., Fan Mode) based on the device profile.
"""

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import DuuxEntity, get_entity_setup_context
from .mqtt import DuuxMqttClient


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Duux select entities from a config entry."""
    context = get_entity_setup_context(hass, config_entry, "select")
    if context is None:
        return

    client, device_id, base_name, model, profile = context
    entities = [
        DuuxSelect(client, device_id, base_name, model, select_id, details)
        for select_id, details in profile["select"].items()
    ]
    async_add_entities(entities)


class DuuxSelect(DuuxEntity, SelectEntity):
    def __init__(
        self,
        client: DuuxMqttClient,
        device_id: str,
        base_name: str,
        model: str,
        select_id: str,
        details: dict,
    ):
        super().__init__(client, device_id, base_name, model)
        self._select_id = select_id
        self._details = details

        self._attr_name = f"{base_name} {details['name']}"
        self._attr_unique_id = f"{DOMAIN}_{device_id}_{select_id}"

        self._attr_icon = details.get("icon")
        self._options_map = details.get("options", {})
        self._attr_options = list(self._options_map.keys())
        self._current_val = None

    @property
    def current_option(self) -> str | None:
        if self._current_val is None:
            return None
        return next(
            (k for k, v in self._options_map.items() if v == self._current_val), None
        )

    async def async_select_option(self, option: str) -> None:
        if option in self._options_map:
            val = self._options_map[option]
            cmd = self._details.get("command_topic")
            if cmd:
                await self._async_publish(f"{cmd} {val}")

    @callback
    def _update_state(self, device_data: dict[str, Any]) -> None:
        state_key = self._details.get("state_key")
        val = device_data.get(state_key)
        if val is not None:
            self._current_val = val
            self.async_write_ha_state()
