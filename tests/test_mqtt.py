import json
import logging
import ssl
from unittest.mock import Mock, patch
from homeassistant.const import CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant

from custom_components.duux_fan_local.mqtt import DuuxMqttClient
from custom_components.duux_fan_local.const import CONF_DEVICE_ID


def test_mqtt_client_initialization(hass: HomeAssistant):
    """Test that the client initializes correctly with config data."""
    config = {
        CONF_DEVICE_ID: "AA:BB:CC:DD:EE:FF",
        "username": "testuser",
        "password": "testpassword",
    }
    client = DuuxMqttClient(hass, config)
    assert client.device_id == "aa:bb:cc:dd:ee:ff"
    assert client.command_topic == "sensor/aa:bb:cc:dd:ee:ff/command"
    assert client.state_topic == "sensor/aa:bb:cc:dd:ee:ff/in"
    assert client._use_tls is True
    assert client._verify_ssl is True
    assert client.available is False
    assert client._mqtt_port == 443


def test_mqtt_client_initialization_with_verify_ssl_false(hass: HomeAssistant):
    """Test that the client initializes correctly with verify_ssl set to False."""
    config = {
        CONF_DEVICE_ID: "AA:BB:CC:DD:EE:FF",
        CONF_VERIFY_SSL: False,
    }
    client = DuuxMqttClient(hass, config)
    assert client._use_tls is True
    assert client._verify_ssl is False


def test_mqtt_client_initialization_with_use_tls_false(hass: HomeAssistant):
    """Test that the client initializes correctly with use_tls set to False."""
    config = {
        CONF_DEVICE_ID: "AA:BB:CC:DD:EE:FF",
        "use_tls": False,
    }
    client = DuuxMqttClient(hass, config)
    assert client.device_id == "aa:bb:cc:dd:ee:ff"
    assert client._use_tls is False
    assert client._mqtt_port == 443


def test_on_message_standard_payload(hass: HomeAssistant):
    """Test parsing a standard single-nested payload (like Whisper Flex)."""
    client = DuuxMqttClient(hass, {CONF_DEVICE_ID: "test_mac"})
    mock_callback = Mock()
    client.register_callback(mock_callback)

    # Simulate standard payload
    payload = {"sub": {"Tune": [{"power": 1, "speed": 10, "mode": 2}]}}

    mock_msg = Mock()
    mock_msg.topic = client.state_topic
    mock_msg.payload = json.dumps(payload)

    with patch.object(hass, "add_job") as mock_add_job:
        client.on_message(None, None, mock_msg)

        # Verify the callback was triggered via add_job
        mock_add_job.assert_called_once_with(
            mock_callback, {"power": 1, "speed": 10, "mode": 2}
        )


def test_on_message_double_nested_payload(hass: HomeAssistant):
    """Test parsing a double-nested payload (like Duux Bright 2)."""
    client = DuuxMqttClient(hass, {CONF_DEVICE_ID: "test_mac"})
    mock_callback = Mock()
    client.register_callback(mock_callback)

    # Simulate double nested payload
    payload = {
        "sub": {
            "Tune": [
                {
                    "uid": "123456",
                    "rssi": -46,
                    "sub": {
                        "Tune": [{"power": 1, "ppm": 17, "speed": 0, "filter": 51}]
                    },
                }
            ]
        }
    }

    mock_msg = Mock()
    mock_msg.topic = client.state_topic
    mock_msg.payload = json.dumps(payload)

    with patch.object(hass, "add_job") as mock_add_job:
        client.on_message(None, None, mock_msg)

        # Verify the callback was triggered with the *inner* dictionary payload
        mock_add_job.assert_called_once_with(
            mock_callback, {"power": 1, "ppm": 17, "speed": 0, "filter": 51}
        )


def test_on_message_invalid_payload(hass: HomeAssistant, caplog):
    """Test handling of invalid JSON payloads."""
    client = DuuxMqttClient(hass, {CONF_DEVICE_ID: "test_mac"})
    mock_callback = Mock()
    client.register_callback(mock_callback)

    mock_msg = Mock()
    mock_msg.topic = client.state_topic
    mock_msg.payload = "this is not valid json"

    with caplog.at_level(logging.WARNING):
        client.on_message(None, None, mock_msg)
        assert "Could not parse payload" in caplog.text

    # Ensure no callbacks were registered
    assert mock_callback.call_count == 0


def test_on_message_unexpected_structures(hass: HomeAssistant):
    """Test handling of valid JSON payloads without expected Tune dict."""
    client = DuuxMqttClient(hass, {CONF_DEVICE_ID: "test_mac"})
    mock_callback = Mock()
    client.register_callback(mock_callback)

    for payload in [
        [1, 2, 3],
        {"id": "AA:BB:CC:DD:EE:FF", "v": "14.3.10"},
        {"sub": None},
        {"sub": {"Tune": []}},
        {"sub": {"Tune": [None]}},
        {"sub": {"Tune": [{"sub": {"Tune": []}}]}},
    ]:
        mock_msg = Mock()
        mock_msg.topic = client.state_topic
        mock_msg.payload = json.dumps(payload)
        client.on_message(None, None, mock_msg)

    assert mock_callback.call_count == 0


def test_availability_transitions(hass: HomeAssistant):
    """Test broker connection and disconnection update availability."""
    client = DuuxMqttClient(hass, {CONF_DEVICE_ID: "test_mac"})
    mock_avail_cb = Mock()
    client.register_availability_callback(mock_avail_cb)

    with (
        patch.object(client._client, "subscribe") as mock_subscribe,
        patch.object(hass, "add_job") as mock_add_job,
    ):
        client.on_connect(None, None, None, 0)
        assert client.available is True
        mock_subscribe.assert_called_once_with(client.state_topic, qos=1)
        mock_add_job.assert_called_with(mock_avail_cb, True)

        client.on_disconnect(None, None, 1)
        assert client.available is False
        mock_add_job.assert_called_with(mock_avail_cb, False)

        client.on_connect(None, None, None, 5)
        assert client.available is False
        mock_add_job.assert_called_with(mock_avail_cb, False)

    client.unregister_availability_callback(mock_avail_cb)
    assert mock_avail_cb not in client._availability_callbacks


async def test_async_connect_with_tls(hass: HomeAssistant):
    """Test async_connect sets up TLS with system CA verification."""
    config = {
        CONF_DEVICE_ID: "aa:bb:cc:dd:ee:ff",
        "username": "user",
        "password": "pass",
        "use_tls": True,
    }
    client = DuuxMqttClient(hass, config)
    with (
        patch.object(client._client, "tls_set") as mock_tls_set,
        patch.object(client._client, "username_pw_set") as mock_auth,
        patch.object(client._client, "connect") as mock_connect,
        patch.object(client._client, "loop_start") as mock_loop_start,
    ):
        await client.async_connect()
        mock_auth.assert_called_once_with("user", "pass")
        mock_tls_set.assert_called_once_with()
        mock_connect.assert_called_once_with("collector3.cloudgarden.nl", 443, 60)
        mock_loop_start.assert_called_once()


async def test_async_connect_with_tls_and_no_verify_ssl(hass: HomeAssistant):
    """Test async_connect disables cert verification when verify_ssl is False."""
    config = {
        CONF_DEVICE_ID: "aa:bb:cc:dd:ee:ff",
        "use_tls": True,
        CONF_VERIFY_SSL: False,
    }
    client = DuuxMqttClient(hass, config)
    with (
        patch.object(client._client, "tls_set") as mock_tls_set,
        patch.object(client._client, "tls_set_context") as mock_tls_set_context,
        patch.object(client._client, "connect") as mock_connect,
        patch.object(client._client, "loop_start") as mock_loop_start,
    ):
        await client.async_connect()
        mock_tls_set.assert_not_called()
        mock_tls_set_context.assert_called_once()
        context = mock_tls_set_context.call_args[0][0]
        assert isinstance(context, ssl.SSLContext)
        assert context.check_hostname is False
        assert context.verify_mode == ssl.CERT_NONE
        mock_connect.assert_called_once_with("collector3.cloudgarden.nl", 443, 60)
        mock_loop_start.assert_called_once()


async def test_async_connect_without_tls(hass: HomeAssistant):
    """Test async_connect skips tls_set when use_tls is False."""
    config = {
        CONF_DEVICE_ID: "aa:bb:cc:dd:ee:ff",
        "use_tls": False,
        "mqtt_host": "192.168.1.100",
        "mqtt_port": 1883,
    }
    client = DuuxMqttClient(hass, config)
    with (
        patch.object(client._client, "tls_set") as mock_tls_set,
        patch.object(client._client, "connect") as mock_connect,
        patch.object(client._client, "loop_start") as mock_loop_start,
    ):
        await client.async_connect()
        mock_tls_set.assert_not_called()
        mock_connect.assert_called_once_with("192.168.1.100", 1883, 60)
        mock_loop_start.assert_called_once()


async def test_async_connect_raises_oserror(hass: HomeAssistant):
    """Test async_connect propagates OSError and does not start loop on failure."""
    import pytest

    config = {
        CONF_DEVICE_ID: "aa:bb:cc:dd:ee:ff",
        "use_tls": False,
    }
    client = DuuxMqttClient(hass, config)
    with (
        patch.object(
            client._client, "connect", side_effect=OSError("Connection refused")
        ),
        patch.object(client._client, "loop_start") as mock_loop_start,
    ):
        with pytest.raises(OSError):
            await client.async_connect()
        mock_loop_start.assert_not_called()
