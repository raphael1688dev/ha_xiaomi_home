"""Unit tests for the registry migration at start: entity IDs are kept."""
from unittest.mock import MagicMock, patch

import pytest

from custom_components.xiaomi_home import _async_migrate_legacy_entities
from custom_components.xiaomi_home.miot.miot_device import MIoTDevice
from custom_components.xiaomi_home.miot.miot_spec import MIoTSpecInstance

_ER = "custom_components.xiaomi_home.entity_registry"


@pytest.mark.asyncio
async def test_migration_legacy_action_orphans() -> None:
    """Test that Phase 1 removes action orphans with unique_id == entity_id."""
    hass_mock: MagicMock = MagicMock()
    entry_id: str = "test_entry"

    # Mock entity registry
    er_mock: MagicMock = MagicMock()

    # Mock entities:
    # 1. An action orphan (button domain, unique_id == entity_id)
    orphan_entry: MagicMock = MagicMock()
    orphan_entry.domain = "button"
    orphan_entry.unique_id = "button.my_action"
    orphan_entry.entity_id = "button.my_action"

    # 2. A normal entity (domain sensor, unique_id != entity_id)
    normal_entry: MagicMock = MagicMock()
    normal_entry.domain = "sensor"
    normal_entry.unique_id = "unique_123"
    normal_entry.entity_id = "sensor.my_sensor"

    # Set up entries return for config entry
    entries_list: list[MagicMock] = [orphan_entry, normal_entry]

    with patch(f"{_ER}.async_get", return_value=er_mock), \
         patch(f"{_ER}.async_entries_for_config_entry",
               return_value=entries_list):

        await _async_migrate_legacy_entities(hass_mock, entry_id, [])

        # Phase 1 should remove the orphan_entry by its entity_id
        er_mock.async_remove.assert_any_call("button.my_action")
        # Should not remove the normal entry
        for removed in er_mock.async_remove.call_args_list:
            assert removed[0][0] != "sensor.my_sensor"


def _sensor_spec(description_trans: str) -> MIoTSpecInstance:
    """A temperature sensor whose property has the given translated name."""
    return MIoTSpecInstance.load({
        "urn": "urn:miot-spec-v2:device:temperature-humidity-sensor:"
               "0000A00A:miaomiaoce-t2:1",
        "name": "temperature-humidity-sensor",
        "description": "Temperature Humidity Sensor",
        "description_trans": "Temperature Humidity Sensor",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:temperature-humidity-sensor:"
                    "00007814:miaomiaoce-t2:1",
            "name": "temperature-humidity-sensor",
            "description": "Temperature Humidity Sensor",
            "description_trans": "Sensor",
            "properties": [{
                "iid": 1,
                "type": "urn:miot-spec-v2:property:temperature:00000020:"
                        "miaomiaoce-t2:1",
                "name": "temperature",
                "description": "Temperature",
                "description_trans": description_trans,
                "format": "float", "access": ["read", "notify"],
                "unit": "celsius", "value_range": [-30, 100, 0.1],
                "value_list": None,
            }],
            "events": [],
            "actions": [],
        }],
    })


def _sensor_device(description_trans: str = "Temperature") -> MIoTDevice:
    miot_client = MagicMock()
    miot_client.area_name_rule = "none"
    miot_client.cloud_server = "cn"
    device = MIoTDevice(
        miot_client=miot_client,
        device_info={"did": "123456", "name": "Bedroom Sensor",
                     "model": "miaomiaoce.sensor_ht.t2"},
        spec_instance=_sensor_spec(description_trans))
    device.spec_transform()
    return device


def _temperature_uid(device: MIoTDevice) -> str:
    prop = device.prop_list["sensor"][0]
    return device.gen_prop_unique_id(
        spec_name=prop.name, siid=prop.service.iid, piid=prop.iid)


def _registry_entry(domain: str, unique_id: str, entity_id: str) -> MagicMock:
    entry = MagicMock()
    entry.domain = domain
    entry.unique_id = unique_id
    entry.entity_id = entity_id
    return entry


async def _migrate(device: MIoTDevice, entries: list) -> MagicMock:
    """Run the startup migration on a mocked registry; return the registry."""
    er_mock = MagicMock()
    with patch(f"{_ER}.async_get", return_value=er_mock), \
         patch(f"{_ER}.async_entries_for_config_entry",
               return_value=entries):
        await _async_migrate_legacy_entities(
            MagicMock(), "01JENTRYID", [device])
    return er_mock


@pytest.mark.asyncio
async def test_entity_id_renamed_by_the_user_is_kept() -> None:
    """An ID the user picked in Home Assistant survives a restart."""
    device = _sensor_device()
    entry = _registry_entry(
        "sensor", _temperature_uid(device), "sensor.bedroom_temperature")

    er_mock = await _migrate(device, [entry])

    er_mock.async_update_entity.assert_not_called()


@pytest.mark.asyncio
async def test_entity_id_is_kept_when_the_name_changes() -> None:
    """A newer translation (cloud update, rule fix, Update conversion rules)
    changes the ID the integration would suggest; the existing ID stays so
    automations that use it keep working."""
    old_device = _sensor_device("Temperature")
    old_id = old_device.get_expected_entity_ids()[
        _temperature_uid(old_device)]
    device = _sensor_device("Indoor Temperature")
    new_id = device.get_expected_entity_ids()[_temperature_uid(device)]
    assert new_id != old_id
    entry = _registry_entry("sensor", _temperature_uid(device), old_id)

    er_mock = await _migrate(device, [entry])

    er_mock.async_update_entity.assert_not_called()


@pytest.mark.asyncio
async def test_legacy_format_entity_ids_are_kept() -> None:
    """IDs in the format of the official integration (and of this fork
    before r17) are no longer moved: automations use them."""
    device = _sensor_device()
    uid = _temperature_uid(device)
    main_uid = device.gen_device_unique_id()
    entries = [
        _registry_entry("sensor", uid, f"sensor.{uid}"),
        _registry_entry("sensor", main_uid, f"sensor.{main_uid}"),
    ]

    er_mock = await _migrate(device, entries)

    er_mock.async_update_entity.assert_not_called()


@pytest.mark.asyncio
async def test_diagnostic_sensor_renamed_by_the_user_is_kept() -> None:
    device = _sensor_device()
    entry = _registry_entry(
        "sensor", f"01JENTRYID_{device.did}_control_path",
        "sensor.bedroom_sensor_path")

    er_mock = await _migrate(device, [entry])

    er_mock.async_update_entity.assert_not_called()
