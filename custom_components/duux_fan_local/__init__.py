"""
The Duux Fan Local integration.
This module sets up the integration and handles the migration of older configuration entries.
"""

from __future__ import annotations
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import CONF_USE_TLS, DOMAIN
from .mqtt import DuuxMqttClient

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.FAN,
    Platform.NUMBER,
    Platform.SWITCH,
    Platform.SENSOR,
    Platform.SELECT,
    Platform.BINARY_SENSOR,
    Platform.HUMIDIFIER,
    Platform.CLIMATE,
]


async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Migrate old entry."""
    _LOGGER.debug("Migrating from version %s", config_entry.version)

    if config_entry.version > 3:
        # Downgrade from a future version is not supported
        return False

    new_data = {**config_entry.data}
    changed = False
    version = config_entry.version

    if version == 1:
        # Ensure model is set if it was missing in very old entries
        if "model" not in new_data:
            new_data["model"] = "whisper_flex_2"
        if CONF_USE_TLS not in new_data:
            new_data[CONF_USE_TLS] = False
        version = 2
        changed = True

    if version == 2:
        if CONF_USE_TLS not in new_data:
            new_data[CONF_USE_TLS] = False
        if CONF_VERIFY_SSL not in new_data:
            new_data[CONF_VERIFY_SSL] = True
        version = 3
        changed = True

    if new_data.get("model") == "dehumidifier":
        new_data["model"] = "bora_smart"
        changed = True

    if changed:
        hass.config_entries.async_update_entry(
            config_entry, data=new_data, version=version
        )

    _LOGGER.info("Migration to version %s successful", config_entry.version)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Duux Fan from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    missing_defaults: dict[str, Any] = {}
    if CONF_USE_TLS not in entry.data:
        missing_defaults[CONF_USE_TLS] = False
    if CONF_VERIFY_SSL not in entry.data:
        missing_defaults[CONF_VERIFY_SSL] = True
    if missing_defaults:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, **missing_defaults}
        )

    # Create and connect the MQTT client
    client = DuuxMqttClient(hass, entry.data)
    try:
        await client.async_connect()
    except OSError as err:
        raise ConfigEntryNotReady(
            f"Failed to connect to Duux MQTT broker: {err}"
        ) from err

    hass.data[DOMAIN][entry.entry_id] = client

    try:
        # Forward the setup to platforms
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        await hass.async_add_executor_job(client.disconnect)
        raise

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        client: DuuxMqttClient = hass.data[DOMAIN].pop(entry.entry_id)
        # The disconnect call is blocking, so it must be run in an executor
        await hass.async_add_executor_job(client.disconnect)

    return unload_ok
