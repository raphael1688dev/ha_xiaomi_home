"""Switching from the official Xiaomi Home integration keeps entity IDs.

The official integration registers unique IDs with a `xiaomi_home.` prefix,
this one without it. After a switch every entity was created again under a
new entity ID, and the official one was left unavailable with the
automations that used it (raphael1688dev/ha_xiaomi_home issue 9). These
tests run the start-up migration on Home Assistant's own entity registry.
"""
# pylint: disable=protected-access
import tempfile
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.xiaomi_home import _async_migrate_legacy_entities
from custom_components.xiaomi_home.miot.const import DOMAIN
from custom_components.xiaomi_home.miot.miot_spec import MIoTSpecService

from .test_migration import _sensor_device, _temperature_uid


@pytest_asyncio.fixture(name="registry")
async def _registry_fixture():
    """A real entity registry and a config entry of this integration."""
    hass = HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    dr.async_setup(hass)
    await dr.async_load(hass, load_empty=True)
    await er.async_load(hass, load_empty=True)
    entry = ConfigEntry(
        version=1, minor_version=1, domain=DOMAIN, title="Xiaomi", data={},
        options={}, source="user", unique_id=None, discovery_keys={},
        subentries_data=None)
    hass.config_entries._entries[entry.entry_id] = entry
    yield SimpleNamespace(hass=hass, reg=er.async_get(hass), entry=entry)
    await hass.async_stop(force=True)


def _register(registry, unique_id: str, object_id: str) -> str:
    return registry.reg.async_get_or_create(
        "sensor", DOMAIN, unique_id, suggested_object_id=object_id,
        config_entry=registry.entry).entity_id


def _add_current_entity(registry, device) -> str:
    """What the sensor platform does when it adds the entity."""
    uid = _temperature_uid(device)
    object_id = device.get_expected_entity_ids()[uid].split(".", 1)[1]
    return _register(registry, uid, object_id)


async def _migrate(registry, device) -> None:
    await _async_migrate_legacy_entities(
        registry.hass, registry.entry.entry_id, [device])


@pytest.mark.asyncio
async def test_switch_from_the_official_integration_keeps_the_id(
        registry) -> None:
    device = _sensor_device()
    uid = _temperature_uid(device)
    official_id = _register(registry, f"{DOMAIN}.{uid}", uid)
    assert official_id == f"sensor.{uid}"  # the official format

    await _migrate(registry, device)

    assert _add_current_entity(registry, device) == official_id
    assert registry.reg.async_get(official_id).unique_id == uid
    assert len(registry.reg.entities) == 1


@pytest.mark.asyncio
async def test_recent_duplicate_is_replaced_by_the_official_entity(
        registry) -> None:
    """A switch with an earlier version created a second entity; the
    official one, which the automations use, takes its place again."""
    device = _sensor_device()
    uid = _temperature_uid(device)
    official_id = _register(registry, f"{DOMAIN}.{uid}", uid)
    duplicate_id = _add_current_entity(registry, device)
    assert duplicate_id != official_id

    await _migrate(registry, device)

    assert registry.reg.async_get(duplicate_id) is None
    assert _add_current_entity(registry, device) == official_id
    assert len(registry.reg.entities) == 1


@pytest.mark.asyncio
async def test_old_duplicate_is_kept(registry) -> None:
    """A user who switched long ago already moved their automations to the
    newer entity; it stays, and the official one stays unused."""
    device = _sensor_device()
    uid = _temperature_uid(device)
    official_id = _register(registry, f"{DOMAIN}.{uid}", uid)
    duplicate_id = _add_current_entity(registry, device)
    later = dt_util.utcnow() + timedelta(days=31)

    with patch("custom_components.xiaomi_home.dt_util.utcnow",
               return_value=later):
        await _migrate(registry, device)

    assert _add_current_entity(registry, device) == duplicate_id
    assert registry.reg.async_get(official_id).unique_id == f"{DOMAIN}.{uid}"


@pytest.mark.asyncio
async def test_entity_ids_are_never_renamed(registry) -> None:
    device = _sensor_device()
    uid = _temperature_uid(device)
    current_id = _register(registry, uid, "bedroom_temperature")

    await _migrate(registry, device)

    assert _add_current_entity(registry, device) == current_id
    assert current_id == "sensor.bedroom_temperature"


@pytest.mark.asyncio
async def test_official_entity_of_a_removed_feature_is_left_alone(
        registry) -> None:
    device = _sensor_device()
    gone_id = _register(registry, f"{DOMAIN}.no_longer_there_p_9_9",
                        "no_longer_there_p_9_9")

    await _migrate(registry, device)

    assert registry.reg.async_get(gone_id).unique_id == (
        f"{DOMAIN}.no_longer_there_p_9_9")


@pytest.mark.asyncio
async def test_service_entity_without_description_is_taken_over(
        registry) -> None:
    """The official integration once registered service entities as
    {device}_s_{siid}, without the service description."""
    service = MagicMock(spec=MIoTSpecService)
    service.iid = 2
    service.description = "Indicator Light"
    device = MagicMock()
    device.get_expected_entity_ids.return_value = {
        "yeelink_cn_1_lamp_s_2_Indicator Light": "light.cn_1_lamp"}
    device.gen_device_unique_id.return_value = "yeelink_cn_1_lamp"
    device.entity_list = {"light": [SimpleNamespace(spec=service)]}
    device.gen_service_unique_id.side_effect = (
        lambda siid, description: f"yeelink_cn_1_lamp_s_{siid}_{description}")
    light_id = registry.reg.async_get_or_create(
        "light", DOMAIN, f"{DOMAIN}.yeelink_cn_1_lamp_s_2",
        suggested_object_id="yeelink_cn_1_lamp_s_2",
        config_entry=registry.entry).entity_id

    await _migrate(registry, device)

    assert registry.reg.async_get(light_id).unique_id == (
        "yeelink_cn_1_lamp_s_2_Indicator Light")
