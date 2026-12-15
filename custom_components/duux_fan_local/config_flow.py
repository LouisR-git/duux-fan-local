"""
Configuration flow for Duux Fan Local.
Handles UI setup, discovering devices, and testing the MQTT connection.
"""

from __future__ import annotations
import logging
import threading
from dataclasses import dataclass
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_NAME, CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

from .const import (
    DOMAIN,
    CONF_DEVICE_ID,
    CONF_MODEL,
    CONF_MQTT_HOST,
    CONF_MQTT_PORT,
    CONF_USE_TLS,
    MODELS,
    MQTT_HOST,
    MQTT_PORT,
    MQTT_TIMEOUT,
    TOPIC_STATE,
)
from .mqtt import configure_mqtt_tls, create_mqtt_client

_LOGGER = logging.getLogger(__name__)


def _build_mqtt_schema(
    username: str | None = None,
    password: str | None = None,
    mqtt_host: str = MQTT_HOST,
    mqtt_port: int = MQTT_PORT,
    use_tls: bool = True,
    verify_ssl: bool = True,
) -> vol.Schema:
    """Build the schema for MQTT broker connection settings."""
    username_opt = (
        vol.Optional(CONF_USERNAME, description={"suggested_value": username})
        if username is not None
        else vol.Optional(CONF_USERNAME)
    )
    password_opt = (
        vol.Optional(CONF_PASSWORD, description={"suggested_value": password})
        if password is not None
        else vol.Optional(CONF_PASSWORD)
    )
    return vol.Schema(
        {
            username_opt: str,
            password_opt: str,
            vol.Optional(CONF_MQTT_HOST, default=mqtt_host): str,
            vol.Optional(CONF_MQTT_PORT, default=mqtt_port): int,
            vol.Optional(CONF_USE_TLS, default=use_tls): bool,
            vol.Optional(CONF_VERIFY_SSL, default=verify_ssl): bool,
        }
    )


def test_broker_connection(
    username: str | None,
    password: str | None,
    host: str,
    port: int,
    use_tls: bool = True,
    verify_ssl: bool = True,
) -> bool:
    """Test connection to the MQTT broker."""
    client = create_mqtt_client()
    if username:
        client.username_pw_set(username, password)
    configure_mqtt_tls(client, use_tls, verify_ssl)
    try:
        client.connect(host, port, 60)
        client.disconnect()
        return True
    except (OSError, ConnectionRefusedError) as e:
        _LOGGER.error("MQTT connection error: %s", e)
        return False
    except Exception as e:
        if isinstance(e, ImportError):
            _LOGGER.error(
                "paho-mqtt library not found. Please ensure it's in requirements."
            )
        else:
            _LOGGER.error("An unexpected error occurred during connection test: %s", e)
        return False


@dataclass
class MqttCredentials:
    """MQTT connection credentials."""

    device_id: str
    username: str | None = None
    password: str | None = None
    host: str = MQTT_HOST
    port: int = MQTT_PORT
    use_tls: bool = True
    verify_ssl: bool = True


def test_device_connection(credentials: MqttCredentials) -> bool:
    """Tests the connection to the Duux MQTT broker by listening for a message."""
    connection_event = threading.Event()
    connection_refused = False

    def on_connect(client, userdata, flags, rc):
        nonlocal connection_refused
        if rc == 0:
            client.subscribe(TOPIC_STATE.format(device_id=credentials.device_id))
        else:
            connection_refused = True
            connection_event.set()

    def on_message(client, userdata, msg):
        connection_event.set()

    client = create_mqtt_client()
    if credentials.username:
        client.username_pw_set(credentials.username, credentials.password)
    client.on_connect = on_connect
    client.on_message = on_message
    configure_mqtt_tls(client, credentials.use_tls, credentials.verify_ssl)

    try:
        client.connect(credentials.host, credentials.port, 60)
        client.loop_start()
        connected = connection_event.wait(timeout=MQTT_TIMEOUT)
        client.loop_stop()
        client.disconnect()
        return connected and not connection_refused
    except (OSError, ConnectionRefusedError) as e:
        _LOGGER.error("MQTT connection error: %s", e)
        return False
    except Exception as e:
        if isinstance(e, ImportError):
            _LOGGER.error(
                "paho-mqtt library not found. Please ensure it's in requirements."
            )
        else:
            _LOGGER.error("An unexpected error occurred during connection test: %s", e)
        return False


class DuuxFanConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Duux Fan."""

    VERSION = 3

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._username: str | None = None
        self._password: str | None = None
        self._mqtt_host: str = MQTT_HOST
        self._mqtt_port: int = MQTT_PORT
        self._use_tls: bool = True
        self._verify_ssl: bool = True

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the first step of the flow: MQTT credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self._username = user_input.get(CONF_USERNAME)
            self._password = user_input.get(CONF_PASSWORD)
            self._mqtt_host = user_input.get(CONF_MQTT_HOST, MQTT_HOST)
            self._mqtt_port = user_input.get(CONF_MQTT_PORT, MQTT_PORT)
            self._use_tls = user_input.get(CONF_USE_TLS, True)
            self._verify_ssl = user_input.get(CONF_VERIFY_SSL, True)

            is_connected = await self.hass.async_add_executor_job(
                test_broker_connection,
                self._username,
                self._password,
                self._mqtt_host,
                self._mqtt_port,
                self._use_tls,
                self._verify_ssl,
            )

            if is_connected:
                return await self.async_step_device()

            errors["base"] = "cannot_connect"

        data_schema = _build_mqtt_schema()

        return self.async_show_form(
            step_id="user", data_schema=data_schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DuuxFanOptionsFlow:
        """Return the options flow handler for this integration."""
        flow = DuuxFanOptionsFlow()
        if not hasattr(config_entries.OptionsFlow, "config_entry"):
            flow._config_entry = config_entry
        return flow

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the second step of the flow: device details."""
        errors: dict[str, str] = {}

        if user_input is not None:
            user_input[CONF_DEVICE_ID] = user_input[CONF_DEVICE_ID].lower()

            await self.async_set_unique_id(user_input[CONF_DEVICE_ID])
            self._abort_if_unique_id_configured()

            # For local brokers (no TLS or self-signed cert), skip the device-message
            # wait — the broker accepts the connection but may not have messages yet.
            if not self._use_tls or not self._verify_ssl:
                return self._create_device_entry(user_input)

            credentials = MqttCredentials(
                device_id=user_input[CONF_DEVICE_ID],
                username=self._username,
                password=self._password,
                host=self._mqtt_host,
                port=self._mqtt_port,
                use_tls=self._use_tls,
                verify_ssl=self._verify_ssl,
            )

            is_connected = await self.hass.async_add_executor_job(
                test_device_connection,
                credentials,
            )

            if is_connected:
                return self._create_device_entry(user_input)

            errors["base"] = "cannot_connect"

        data_schema = vol.Schema(
            {
                vol.Required(CONF_MODEL): vol.In(MODELS),
                vol.Required(CONF_NAME): str,
                vol.Required(CONF_DEVICE_ID): str,
            }
        )

        return self.async_show_form(
            step_id="device", data_schema=data_schema, errors=errors
        )

    def _create_device_entry(self, user_input: dict[str, Any]) -> FlowResult:
        """Create the config entry after a successful connection."""
        data = {
            CONF_MODEL: user_input[CONF_MODEL],
            CONF_NAME: user_input[CONF_NAME],
            CONF_DEVICE_ID: user_input[CONF_DEVICE_ID],
            CONF_MQTT_HOST: self._mqtt_host,
            CONF_MQTT_PORT: self._mqtt_port,
            CONF_USE_TLS: self._use_tls,
            CONF_VERIFY_SSL: self._verify_ssl,
        }
        if self._username:
            data[CONF_USERNAME] = self._username
        if self._password:
            data[CONF_PASSWORD] = self._password
        return self.async_create_entry(title=user_input[CONF_NAME], data=data)


class DuuxFanOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow to update MQTT broker settings without re-adding."""

    _config_entry: config_entries.ConfigEntry | None = None

    def _get_entry(self) -> config_entries.ConfigEntry:
        """Return the active config entry across supported Home Assistant versions."""
        if hasattr(type(self), "config_entry"):
            return self.config_entry
        if self._config_entry is not None:
            return self._config_entry
        return self.hass.config_entries.async_get_entry(self.handler)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage MQTT broker options for an existing device entry."""
        errors: dict[str, str] = {}
        entry = self._get_entry()

        if user_input is not None:
            username = user_input.get(CONF_USERNAME) or None
            password = user_input.get(CONF_PASSWORD) or None
            mqtt_host = user_input.get(CONF_MQTT_HOST, MQTT_HOST)
            mqtt_port = user_input.get(CONF_MQTT_PORT, MQTT_PORT)
            use_tls = user_input.get(CONF_USE_TLS, True)
            verify_ssl = user_input.get(CONF_VERIFY_SSL, True)

            is_connected = await self.hass.async_add_executor_job(
                test_broker_connection,
                username,
                password,
                mqtt_host,
                mqtt_port,
                use_tls,
                verify_ssl,
            )

            if is_connected:
                new_data = {
                    **entry.data,
                    CONF_MQTT_HOST: mqtt_host,
                    CONF_MQTT_PORT: mqtt_port,
                    CONF_USE_TLS: use_tls,
                    CONF_VERIFY_SSL: verify_ssl,
                }
                if username:
                    new_data[CONF_USERNAME] = username
                else:
                    new_data.pop(CONF_USERNAME, None)

                if password:
                    new_data[CONF_PASSWORD] = password
                else:
                    new_data.pop(CONF_PASSWORD, None)

                self.hass.config_entries.async_update_entry(entry, data=new_data)
                return self.async_create_entry(title="", data={})

            errors["base"] = "cannot_connect"
            defaults = {
                "username": username,
                "password": password,
                "mqtt_host": mqtt_host,
                "mqtt_port": mqtt_port,
                "use_tls": use_tls,
                "verify_ssl": verify_ssl,
            }
        else:
            defaults = {
                "username": entry.data.get(CONF_USERNAME),
                "password": entry.data.get(CONF_PASSWORD),
                "mqtt_host": entry.data.get(CONF_MQTT_HOST, MQTT_HOST),
                "mqtt_port": entry.data.get(CONF_MQTT_PORT, MQTT_PORT),
                "use_tls": entry.data.get(CONF_USE_TLS, True),
                "verify_ssl": entry.data.get(CONF_VERIFY_SSL, True),
            }

        return self.async_show_form(
            step_id="init",
            data_schema=_build_mqtt_schema(**defaults),
            errors=errors,
        )
