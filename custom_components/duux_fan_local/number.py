"""
Number platform for the Duux Fan Local integration.
Dynamically creates NumberEntities (e.g., Speed slider) based on the device profile.
"""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.const import UnitOfTime

from .const import DOMAIN
from .entity import DuuxEntity, get_entity_setup_context
from .mqtt import DuuxMqttClient


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Duux number entities from a config entry."""
    context = get_entity_setup_context(hass, config_entry, "numbers")
    if context is None:
        return

    client, device_id, base_name, model, profile = context
    entities = [
        DuuxNumber(client, device_id, base_name, model, number_id, details)
        for number_id, details in profile["numbers"].items()
    ]
    async_add_entities(entities)


class DuuxNumber(DuuxEntity, NumberEntity):
    _attr_mode = NumberMode.SLIDER

    def __init__(
        self,
        client: DuuxMqttClient,
        device_id: str,
        base_name: str,
        model: str,
        number_id: str,
        details: dict,
    ):
        super().__init__(client, device_id, base_name, model)
        self._number_id = number_id
        self._details = details

        self._attr_name = f"{base_name} {details['name']}"
        self._attr_unique_id = f"{DOMAIN}_{device_id}_{number_id}"

        self._attr_native_min_value = float(details.get("min", 1.0))
        self._attr_native_max_value = float(details.get("max", 100.0))
        self._attr_native_step = float(details.get("step", 1.0))

        if details.get("unit"):
            if details["unit"] == "h":
                self._attr_native_unit_of_measurement = UnitOfTime.HOURS
            else:
                self._attr_native_unit_of_measurement = details["unit"]

        self._attr_icon = details.get("icon")
        self._attr_native_value = self._attr_native_min_value

    async def async_set_native_value(self, value: float) -> None:
        cmd_topic = self._details.get("command_topic")
        if cmd_topic:
            val = int(round(value))
            await self._async_publish(f"{cmd_topic} {val}")

    @callback
    def _update_state(self, device_data: dict):
        state_key = self._details.get("state_key")
        val = device_data.get(state_key)
        if val is not None:
            self._attr_native_value = float(val)
            self.async_write_ha_state()
