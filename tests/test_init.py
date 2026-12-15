from unittest.mock import patch

import pytest
from homeassistant.const import CONF_VERIFY_SSL
from homeassistant.exceptions import ConfigEntryNotReady
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.duux_fan_local.const import DOMAIN
from custom_components.duux_fan_local import async_migrate_entry, async_setup_entry


async def test_async_migrate_entry_v1_to_v3(hass):
    """Test successful migration of a config entry from version 1 to version 3."""

    # Create a mock config entry for Version 1
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={
            "device_id": "aa:bb:cc:dd:ee:ff",
            "name": "My Old Whisper Fan",
            # Notice "model" is missing, representing a very old V1 config
        },
    )

    # Add it to hass
    config_entry.add_to_hass(hass)

    # Perform the migration using Home Assistant's real async_update_entry
    result = await async_migrate_entry(hass, config_entry)

    # Ensure migration was successful
    assert result is True
    # Ensure version is bumped
    assert config_entry.version == 3
    # Ensure default model and TLS defaults are added
    assert config_entry.data["model"] == "whisper_flex_2"
    assert config_entry.data["use_tls"] is False
    assert config_entry.data[CONF_VERIFY_SSL] is True
    # Ensure previous data is preserved
    assert config_entry.data["device_id"] == "aa:bb:cc:dd:ee:ff"
    assert config_entry.data["name"] == "My Old Whisper Fan"


async def test_async_migrate_entry_v2_to_v3_preserves_use_tls(hass):
    """Test migration from v2 to v3 adds verify_ssl=True and preserves use_tls."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            "device_id": "aa:bb:cc:dd",
            "name": "Bright 2",
            "model": "bright_2",
            "use_tls": True,
        },
    )
    config_entry.add_to_hass(hass)

    result = await async_migrate_entry(hass, config_entry)

    assert result is True
    assert config_entry.version == 3
    assert config_entry.data["use_tls"] is True
    assert config_entry.data[CONF_VERIFY_SSL] is True


async def test_async_migrate_entry_v2_to_v3_without_use_tls(hass):
    """Test migration from legacy v2 without use_tls sets use_tls=False and verify_ssl=True."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            "device_id": "aa:bb:cc:dd",
            "name": "Bright 2",
            "model": "bright_2",
        },
    )
    config_entry.add_to_hass(hass)

    result = await async_migrate_entry(hass, config_entry)

    assert result is True
    assert config_entry.version == 3
    assert config_entry.data["use_tls"] is False
    assert config_entry.data[CONF_VERIFY_SSL] is True


async def test_async_migrate_entry_already_v3(hass):
    """Test that migration does not modify an already v3 config entry."""

    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={
            "device_id": "aa:bb:cc:dd",
            "name": "Bright 2",
            "model": "bright_2",
            "use_tls": True,
            CONF_VERIFY_SSL: True,
        },
    )

    config_entry.add_to_hass(hass)

    with patch(
        "homeassistant.config_entries.ConfigEntries.async_update_entry"
    ) as mock_update:
        result = await async_migrate_entry(hass, config_entry)

        # Migration should just pass and return True
        assert result is True
        assert config_entry.version == 3

        # Ensure async_update_entry was NEVER called because no migration was needed
        mock_update.assert_not_called()


async def test_async_migrate_entry_future_version_returns_false(hass):
    """Test that downgrading from a future version fails gracefully."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=4,
        data={"device_id": "aa:bb:cc:dd", "name": "Bright 2", "model": "bright_2"},
    )
    config_entry.add_to_hass(hass)

    result = await async_migrate_entry(hass, config_entry)
    assert result is False


async def test_async_migrate_entry_dehumidifier_model_to_bora_smart(hass):
    """Test that model 'dehumidifier' is migrated to 'bora_smart'."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            "device_id": "aa:bb:cc:dd",
            "name": "Dehumidifier",
            "model": "dehumidifier",
        },
    )
    config_entry.add_to_hass(hass)

    result = await async_migrate_entry(hass, config_entry)

    assert result is True
    assert config_entry.data["model"] == "bora_smart"
    assert config_entry.data[CONF_VERIFY_SSL] is True
    assert config_entry.version == 3


async def test_async_setup_entry_raises_config_entry_not_ready_on_oserror(hass):
    """Test async_setup_entry raises ConfigEntryNotReady when broker connection fails."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            "device_id": "aa:bb:cc:dd:ee:ff",
            "name": "Bright 2",
            "model": "bright_2",
        },
    )
    config_entry.add_to_hass(hass)

    with patch(
        "custom_components.duux_fan_local.mqtt.DuuxMqttClient.async_connect",
        side_effect=OSError("Broker unreachable"),
    ):
        with pytest.raises(ConfigEntryNotReady):
            await async_setup_entry(hass, config_entry)


async def test_async_setup_entry_sets_use_tls_false_when_missing(hass):
    """Test async_setup_entry sets use_tls to False for legacy entries without use_tls."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            "device_id": "aa:bb:cc:dd:ee:ff",
            "name": "Living Room Fan",
            "model": "whisper_flex_2",
        },
    )
    config_entry.add_to_hass(hass)

    with (
        patch("custom_components.duux_fan_local.mqtt.DuuxMqttClient.async_connect"),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
            return_value=True,
        ),
    ):
        result = await async_setup_entry(hass, config_entry)
        assert result is True
        assert config_entry.data["use_tls"] is False
        assert config_entry.data[CONF_VERIFY_SSL] is True


async def test_async_setup_entry_disconnects_on_platform_setup_failure(hass):
    """Test async_setup_entry cleans up MQTT client if platform forwarding fails."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={
            "device_id": "aa:bb:cc:dd:ee:ff",
            "name": "Living Room Fan",
            "model": "whisper_flex_2",
            "use_tls": False,
            CONF_VERIFY_SSL: True,
        },
    )
    config_entry.add_to_hass(hass)

    with (
        patch("custom_components.duux_fan_local.mqtt.DuuxMqttClient.async_connect"),
        patch(
            "custom_components.duux_fan_local.mqtt.DuuxMqttClient.disconnect"
        ) as mock_disconnect,
        patch(
            "homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
            side_effect=RuntimeError("Platform failed"),
        ),
    ):
        with pytest.raises(RuntimeError):
            await async_setup_entry(hass, config_entry)

        mock_disconnect.assert_called_once()
        assert config_entry.entry_id not in hass.data[DOMAIN]
