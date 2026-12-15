"""Unit tests for Duux entity base and platform implementations."""

from unittest.mock import MagicMock

import pytest
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC

from custom_components.duux_fan_local.binary_sensor import (
    DuuxBinarySensor,
    async_setup_entry as async_setup_binary_sensors,
)
from custom_components.duux_fan_local.const import DOMAIN
from custom_components.duux_fan_local.devices import DEVICE_PROFILES
from custom_components.duux_fan_local.entity import DuuxEntity
from custom_components.duux_fan_local.fan import (
    DuuxFan,
    async_setup_entry as async_setup_fan,
)
from custom_components.duux_fan_local.number import (
    DuuxNumber,
    async_setup_entry as async_setup_numbers,
)
from custom_components.duux_fan_local.select import (
    DuuxSelect,
    async_setup_entry as async_setup_selects,
)
from custom_components.duux_fan_local.sensor import (
    DuuxSensor,
    async_setup_entry as async_setup_sensors,
)
from custom_components.duux_fan_local.switch import (
    DuuxSwitch,
    async_setup_entry as async_setup_switches,
)


@pytest.fixture
def mock_client():
    """Return a mocked DuuxMqttClient."""
    client = MagicMock()
    client.available = True
    client.publish = MagicMock()
    client.register_callback = MagicMock()
    client.unregister_callback = MagicMock()
    client.register_availability_callback = MagicMock()
    client.unregister_availability_callback = MagicMock()
    return client


def _make_config_entry(model: str = "whisper_flex_2", name: str = "Living Room"):
    entry = MagicMock()
    entry.entry_id = "test_entry"
    entry.data = {
        "device_id": "aa:bb:cc:dd:ee:ff",
        "name": name,
        "model": model,
    }
    return entry


async def test_entity_base_device_info_and_availability(hass, mock_client):
    """Test DuuxEntity device_info, availability tracking, and callback lifecycle."""
    entity = DuuxEntity(mock_client, "aa:bb:cc:dd:ee:ff", "Salon Fan", "whisper_flex_2")
    entity.hass = hass
    entity.async_write_ha_state = MagicMock()

    info = entity.device_info
    assert info["identifiers"] == {(DOMAIN, "aa:bb:cc:dd:ee:ff")}
    assert info["connections"] == {(CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:ff")}
    assert info["manufacturer"] == "Duux"
    assert info["model"] == "Whisper Flex 2"

    assert entity.available is True
    mock_client.available = False
    assert entity.available is False

    await entity.async_added_to_hass()
    mock_client.register_callback.assert_called_once_with(entity._update_state)
    mock_client.register_availability_callback.assert_called_once_with(
        entity._handle_availability_change
    )

    entity._handle_availability_change(True)
    entity.async_write_ha_state.assert_called_once()

    await entity.async_will_remove_from_hass()
    mock_client.unregister_callback.assert_called_once_with(entity._update_state)
    mock_client.unregister_availability_callback.assert_called_once_with(
        entity._handle_availability_change
    )


async def test_fan_controls_and_partial_updates(hass, mock_client):
    """Test DuuxFan commands and partial payload preservation."""
    profile = DEVICE_PROFILES["whisper_flex_1"]
    fan = DuuxFan(
        mock_client, "aa:bb:cc:dd:ee:ff", "été (Salon)", "whisper_flex_1", profile
    )
    fan.hass = hass
    fan.async_write_ha_state = MagicMock()

    # HA generates entity_id; not forced with raw string replacement
    assert fan.entity_id is None
    assert fan.unique_id == f"{DOMAIN}_aa:bb:cc:dd:ee:ff_fan"

    await fan.async_turn_on()
    mock_client.publish.assert_called_with("tune set power 1")

    await fan.async_turn_on(percentage=50)
    assert mock_client.publish.call_args_list[-1][0][0].startswith("tune set speed ")

    await fan.async_set_percentage(0)
    mock_client.publish.assert_called_with("tune set power 0")

    await fan.async_oscillate(True)
    mock_client.publish.assert_called_with("tune set swing 1")

    await fan.async_set_direction("reverse")
    mock_client.publish.assert_called_with("tune set tilt 1")

    fan._update_state({"power": 1, "speed": 13, "swing": 1, "tilt": 1})
    assert fan.is_on is True
    assert fan.percentage == 50
    assert fan.oscillating is True
    assert fan.current_direction == "reverse"

    # Partial update must not clobber speed/oscillation/direction
    fan._update_state({"power": 0})
    assert fan.is_on is False
    assert fan.percentage == 50
    assert fan.oscillating is True
    assert fan.current_direction == "reverse"


async def test_switch_controls_and_partial_updates(hass, mock_client):
    """Test DuuxSwitch commands, entity_category parsing, and partial updates."""
    details = {
        **DEVICE_PROFILES["whisper_flex_2"]["switches"]["night_mode"],
        "entity_category": "config",
    }
    switch = DuuxSwitch(
        mock_client,
        "aa:bb:cc:dd:ee:ff",
        "Salon",
        "whisper_flex_2",
        "night_mode",
        details,
    )
    switch.hass = hass
    switch.async_write_ha_state = MagicMock()

    assert switch.entity_id is None
    assert switch.entity_category == EntityCategory.CONFIG

    await switch.async_turn_on()
    mock_client.publish.assert_called_with("tune set night 1")
    await switch.async_turn_off()
    mock_client.publish.assert_called_with("tune set night 0")

    switch._update_state({"night": 1})
    assert switch.is_on is True

    # Unrelated / None payload must not turn switch off or raise TypeError
    switch._update_state({"speed": 10})
    assert switch.is_on is True
    switch._update_state({"night": None})
    assert switch.is_on is True


async def test_number_select_sensor_binary_sensor(hass, mock_client):
    """Test DuuxNumber, DuuxSelect, DuuxSensor, and DuuxBinarySensor."""
    # Number
    timer_details = DEVICE_PROFILES["whisper_flex_2"]["numbers"]["timer"]
    number = DuuxNumber(
        mock_client,
        "aa:bb:cc:dd:ee:ff",
        "Salon",
        "whisper_flex_2",
        "timer",
        timer_details,
    )
    number.hass = hass
    number.async_write_ha_state = MagicMock()
    assert number.native_unit_of_measurement == UnitOfTime.HOURS
    await number.async_set_native_value(3.6)
    mock_client.publish.assert_called_with("tune set timer 4")
    number._update_state({"timer": 5})
    assert number.native_value == 5.0

    # Select
    select_details = DEVICE_PROFILES["whisper_flex_2"]["select"]["fan_mode"]
    select = DuuxSelect(
        mock_client,
        "aa:bb:cc:dd:ee:ff",
        "Salon",
        "whisper_flex_2",
        "fan_mode",
        select_details,
    )
    select.hass = hass
    select.async_write_ha_state = MagicMock()
    await select.async_select_option("Natural")
    mock_client.publish.assert_called_with("tune set mode 1")
    select._update_state({"mode": 1})
    assert select.current_option == "Natural"

    # Sensor
    sensor_details = DEVICE_PROFILES["whisper_flex_2"]["sensors"]["battery_level"]
    sensor = DuuxSensor(
        mock_client,
        "aa:bb:cc:dd:ee:ff",
        "Salon",
        "whisper_flex_2",
        "battery_level",
        sensor_details,
    )
    sensor.async_write_ha_state = MagicMock()
    sensor._update_state({"batlvl": 7})
    assert sensor.native_value == 70
    sensor._update_state({"batlvl": "unknown"})
    assert sensor.native_value == "unknown"

    # Binary sensor
    bs_details = DEVICE_PROFILES["bora_smart"]["binary_sensors"]["water_tank_full"]
    bs = DuuxBinarySensor(
        mock_client,
        "aa:bb:cc:dd:ee:ff",
        "Bora",
        "bora_smart",
        "water_tank_full",
        bs_details,
    )
    bs.async_write_ha_state = MagicMock()
    bs._update_state({"err": 8})
    assert bs.is_on is True
    bs._update_state({"err": 0})
    assert bs.is_on is False


async def test_platform_async_setup_entry(hass, mock_client):
    """Test async_setup_entry creates expected entities across platforms."""
    hass.data = {DOMAIN: {"test_entry": mock_client}}
    fan_entry = _make_config_entry("whisper_flex_2")

    for setup_fn, expected_count in [
        (async_setup_fan, 1),
        (async_setup_switches, 2),
        (async_setup_numbers, 2),
        (async_setup_selects, 3),
        (async_setup_sensors, 1),
        (async_setup_binary_sensors, 1),
    ]:
        added = []
        await setup_fn(hass, fan_entry, added.extend)
        assert len(added) == expected_count
