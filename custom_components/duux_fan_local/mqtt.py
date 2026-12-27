"""
MQTT client manager for the Duux Fan Local integration.
Handles the connection to the custom broker and parses incoming state payloads.
"""

import asyncio
from collections.abc import Callable
from datetime import datetime
import json
import logging
import ssl
from typing import Any

import paho.mqtt.client as mqtt
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .const import (
    CONF_DEVICE_ID,
    CONF_MQTT_HOST,
    CONF_MQTT_PORT,
    CONF_USE_TLS,
    DEVICE_TIMEOUT,
    MQTT_HOST,
    MQTT_PORT,
    TOPIC_COMMAND,
    TOPIC_ONLINE,
    TOPIC_STATE,
)

_LOGGER = logging.getLogger(__name__)


def create_mqtt_client() -> mqtt.Client:
    """Create a paho-mqtt client compatible with both v1 and v2 APIs."""
    try:
        from paho.mqtt.enums import CallbackAPIVersion

        return mqtt.Client(CallbackAPIVersion.VERSION1)
    except (ImportError, AttributeError):
        return mqtt.Client()


def _extract_device_data(data: Any) -> dict[str, Any] | None:
    """Extract the inner device payload dictionary from a parsed MQTT message."""
    if not isinstance(data, dict):
        return None
    sub = data.get("sub")
    if not isinstance(sub, dict):
        return None
    tune = sub.get("Tune")
    if not isinstance(tune, list) or not tune or not isinstance(tune[0], dict):
        return None

    device_data = tune[0]
    # Some models like Bright 2 nest the payload again under "sub"
    nested_sub = device_data.get("sub")
    if isinstance(nested_sub, dict):
        nested_tune = nested_sub.get("Tune")
        if (
            isinstance(nested_tune, list)
            and nested_tune
            and isinstance(nested_tune[0], dict)
        ):
            return nested_tune[0]
    return device_data


def configure_mqtt_tls(
    client: mqtt.Client,
    use_tls: bool,
    verify_ssl: bool = True,
) -> None:
    """Configure TLS on a paho-mqtt client."""
    if not use_tls:
        return
    if verify_ssl:
        client.tls_set()
        return

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    client.tls_set_context(context)


class DuuxMqttClient:
    """Manages a single MQTT connection for a Duux device."""

    def __init__(self, hass: HomeAssistant, config: dict):
        """Initialize the client."""
        self.hass = hass
        self.device_id = config[
            CONF_DEVICE_ID
        ].lower()  # Ensure MAC address is lowercase
        self.command_topic = TOPIC_COMMAND.format(device_id=self.device_id)
        self.state_topic = TOPIC_STATE.format(device_id=self.device_id)
        self.online_topic = TOPIC_ONLINE.format(device_id=self.device_id)
        self._username = config.get(CONF_USERNAME)
        self._password = config.get(CONF_PASSWORD)
        self._mqtt_host = config.get(CONF_MQTT_HOST, MQTT_HOST)
        self._mqtt_port = config.get(CONF_MQTT_PORT, MQTT_PORT)
        self._use_tls = config.get(CONF_USE_TLS, True)
        self._verify_ssl = config.get(CONF_VERIFY_SSL, True)
        self._connected = False
        self._device_online = False
        self._cancel_device_timeout: CALLBACK_TYPE | None = None
        self._last_notified_available = False
        self._callbacks: list[Callable[[dict[str, Any]], None]] = []
        self._availability_callbacks: list[Callable[[bool], None]] = []
        self._client = create_mqtt_client()
        self._client.reconnect_delay_set(min_delay=5, max_delay=60)
        self._client.on_connect = self.on_connect
        self._client.on_disconnect = self.on_disconnect
        self._client.on_message = self.on_message

    @property
    def available(self) -> bool:
        """Return True when the broker is connected and the device is reporting."""
        return self._connected and self._device_online

    async def async_connect(self):
        """Asynchronously configure connection and connect to the MQTT broker."""
        loop = asyncio.get_running_loop()

        def configure_tls_and_connect():
            if self._username:
                self._client.username_pw_set(self._username, self._password)
            configure_mqtt_tls(self._client, self._use_tls, self._verify_ssl)
            self._client.connect(self._mqtt_host, self._mqtt_port, 60)

        await loop.run_in_executor(None, configure_tls_and_connect)
        self._client.loop_start()

    def disconnect(self):
        """Disconnect from the MQTT broker."""
        self._connected = False
        self._client.loop_stop()
        self._client.disconnect()
        self.hass.loop.call_soon_threadsafe(self._async_set_device_offline)

    def publish(self, payload: str):
        """Publish a message to the command topic."""
        self._client.publish(self.command_topic, payload, qos=0, retain=False)
        _LOGGER.debug("Published to %s: %s", self.command_topic, payload)

    @callback
    def _async_notify_availability(self) -> None:
        """Notify registered entities when the availability has changed."""
        is_available = self.available
        if is_available == self._last_notified_available:
            return
        self._last_notified_available = is_available
        for availability_callback in list(self._availability_callbacks):
            availability_callback(is_available)

    @callback
    def _async_device_seen(self, has_state: bool) -> None:
        """Restart the offline timeout after a message from the device.

        Only a message with a state brings the device online, so that entities
        never become available with a default or outdated state.
        """
        if not self._connected or not (has_state or self._device_online):
            return
        if self._cancel_device_timeout:
            self._cancel_device_timeout()
        self._cancel_device_timeout = async_call_later(
            self.hass, DEVICE_TIMEOUT, self._async_device_timed_out
        )
        if not self._device_online:
            self._device_online = True
            _LOGGER.info("Duux device %s is online", self.device_id)

    @callback
    def _async_device_timed_out(self, _now: datetime) -> None:
        """Handle a device that stopped reporting."""
        self._cancel_device_timeout = None
        self._async_set_device_offline()

    @callback
    def _async_set_device_offline(self) -> None:
        """Mark the device as offline until it reports its state again."""
        if self._cancel_device_timeout:
            self._cancel_device_timeout()
            self._cancel_device_timeout = None
        if self._device_online:
            self._device_online = False
            _LOGGER.info("Duux device %s is offline", self.device_id)
        self._async_notify_availability()

    def on_connect(self, client, userdata, flags, rc):
        """Handle connection to the broker."""
        if rc == 0:
            self._connected = True
            _LOGGER.info("Connected to Duux MQTT broker for device %s", self.device_id)
            self._client.subscribe([(self.state_topic, 1), (self.online_topic, 1)])
            _LOGGER.info(
                "Subscribed to topics: %s, %s", self.state_topic, self.online_topic
            )
        else:
            self._connected = False
            _LOGGER.error("Failed to connect to Duux MQTT, return code %d", rc)

    def on_disconnect(self, client, userdata, rc):
        """Handle disconnection from the broker."""
        self._connected = False
        if rc != 0:
            _LOGGER.warning(
                "Unexpectedly disconnected from Duux MQTT broker for %s (rc=%d)",
                self.device_id,
                rc,
            )
        else:
            _LOGGER.debug("Disconnected from Duux MQTT broker for %s", self.device_id)
        self.hass.loop.call_soon_threadsafe(self._async_set_device_offline)

    def on_message(self, client, userdata, msg):
        """Handle incoming MQTT messages from the paho-mqtt thread."""
        try:
            data = json.loads(msg.payload)
            _LOGGER.debug("Received message on %s: %s", msg.topic, data)

            if msg.topic == self.online_topic:
                # The broker publishes this last will when the device drops off
                if isinstance(data, dict) and data.get("online") is False:
                    self.hass.loop.call_soon_threadsafe(self._async_set_device_offline)
                return

            device_data = _extract_device_data(data)

            # A retained message says nothing about whether the device is there now
            if not msg.retain:
                self.hass.loop.call_soon_threadsafe(
                    self._async_device_seen, bool(device_data)
                )

            if device_data:
                for update_callback in self._callbacks:
                    self.hass.add_job(update_callback, device_data)
                # After the state updates, so entities come back with a fresh state
                self.hass.loop.call_soon_threadsafe(self._async_notify_availability)
            else:
                _LOGGER.debug(
                    "Parsed device_data is empty or not a dict. Skipping update."
                )
        except (json.JSONDecodeError, TypeError, ValueError, KeyError, IndexError) as e:
            _LOGGER.warning(
                "Could not parse payload on %s: %s (Error: %s)",
                msg.topic,
                msg.payload,
                e,
            )

    def register_callback(self, update_callback):
        """Register a callback to be called on new messages."""
        self._callbacks.append(update_callback)

    def unregister_callback(self, update_callback):
        """Unregister a callback."""
        if update_callback in self._callbacks:
            self._callbacks.remove(update_callback)

    def register_availability_callback(self, availability_callback):
        """Register a callback to be called when the availability changes."""
        self._availability_callbacks.append(availability_callback)

    def unregister_availability_callback(self, availability_callback):
        """Unregister an availability callback."""
        if availability_callback in self._availability_callbacks:
            self._availability_callbacks.remove(availability_callback)
