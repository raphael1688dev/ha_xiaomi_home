"""Unit tests for Home Assistant 2026.10 compliance fixes."""
# pylint: disable=protected-access
import ast
import importlib
import inspect
import json
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.device_tracker import TrackerEntity
from homeassistant.components.event import (
    DoorbellEventType, EventDeviceClass)
from homeassistant.components.humidifier.const import (
    MODE_AUTO, MODE_NORMAL, MODE_SLEEP)
from homeassistant.components.water_heater import WaterHeaterEntity
from homeassistant.helpers.entity import Entity
from homeassistant.exceptions import ConfigEntryError

import custom_components.xiaomi_home as xiaomi_home
from custom_components.xiaomi_home import (
    async_remove_entry, async_setup_entry, async_unload_entry, climate,
    water_heater)
from custom_components.xiaomi_home.miot.const import DOMAIN
from custom_components.xiaomi_home.button import Button
from custom_components.xiaomi_home.device_tracker import DeviceTracker
from custom_components.xiaomi_home.event import Event
from custom_components.xiaomi_home.humidifier import Humidifier
from custom_components.xiaomi_home.light import Light
from custom_components.xiaomi_home.miot.miot_cloud import MIoTOauthClient
from custom_components.xiaomi_home.miot.miot_device import (
    MIoTDevice,
    MIoTActionEntity, MIoTEventEntity, MIoTPropertyEntity, MIoTServiceEntity)
from custom_components.xiaomi_home.miot.miot_error import MIoTOauthError
from custom_components.xiaomi_home.miot.miot_spec import (
    MIoTSpecInstance, MIoTSpecService, MIoTSpecValueListItem)
from custom_components.xiaomi_home.sensor import Sensor
from custom_components.xiaomi_home.text import Text


def _mock_miot_device() -> MagicMock:
    miot_device = MagicMock()
    miot_device.entity_id_prefix = "xiaomi_test"
    miot_device.gen_entity_id = partial(MIoTDevice.gen_entity_id, miot_device)
    miot_device.is_lan_capable = False
    miot_device.online = True
    return miot_device


def _mock_service_entity_data(platform: str, props: list) -> MagicMock:
    spec = MagicMock(spec=MIoTSpecService)
    spec.name = platform
    spec.description = platform
    spec.description_trans = platform
    spec.proprietary = False
    spec.entity_category = None
    spec.iid = 2
    entity_data = MagicMock()
    entity_data.spec = spec
    entity_data.props = props
    entity_data.platform = platform
    entity_data.device_class = None
    return entity_data


def _mode_prop(items: list[tuple[str, int, str]]) -> SimpleNamespace:
    """Build a mode property; names go through the real spec slugify."""
    return SimpleNamespace(
        name="mode",
        value_list=SimpleNamespace(items=[
            MIoTSpecValueListItem.from_spec(
                {"name": name, "value": value, "description": desc})
            for name, value, desc in items
        ]))


def test_humidifier_modes_match_slugified_chinese_names() -> None:
    """Chinese value-list names are slugified to pinyin, the map must match."""
    prop = _mode_prop([
        ("\u6807\u51c6", 0, "Standard"),
        ("\u7761\u7720", 1, "Sleep"),
        ("\u81ea\u52a8", 2, "Auto"),
    ])
    entity = Humidifier(
        miot_device=_mock_miot_device(),
        entity_data=_mock_service_entity_data("dehumidifier", [prop]))

    assert entity._mode_map == {0: MODE_NORMAL, 1: MODE_SLEEP, 2: MODE_AUTO}
    # Dehumidifiers use platform "dehumidifier" but live in the humidifier
    # domain
    assert entity.entity_id.startswith("humidifier.")


@pytest.mark.asyncio
async def test_humidifier_mode_collision_and_legacy_names() -> None:
    """Values must stay selectable, also by their legacy description."""
    prop = _mode_prop([
        ("none", 0, "None"),
        ("constant_speed", 1, "Constant Speed"),
    ])
    entity = Humidifier(
        miot_device=_mock_miot_device(),
        entity_data=_mock_service_entity_data("humidifier", [prop]))

    # The second item would also map to MODE_NORMAL; it keeps its description
    assert entity._mode_map == {0: MODE_NORMAL, 1: "Constant Speed"}
    assert entity.available_modes == [MODE_NORMAL, "Constant Speed"]

    sent: list = []

    async def fake_set_property_async(prop, value, **kwargs):
        # pylint: disable=unused-argument
        sent.append(value)

    entity.set_property_async = fake_set_property_async
    await entity.async_set_mode(MODE_NORMAL)
    await entity.async_set_mode("Constant Speed")
    # Pre-0.5.0 automations used the description of the first item
    await entity.async_set_mode("None")
    assert sent == [0, 1, 0]


def test_binary_property_shown_as_sensor_uses_sensor_domain() -> None:
    """A binary_sensor property added to the sensor platform needs sensor.*."""
    instance = MIoTSpecInstance.load({
        "urn":
            "urn:miot-spec-v2:device:sensor:0000A000:test-s1:1",
        "name":
            "sensor",
        "description":
            "Sensor",
        "description_trans":
            "Sensor",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:contact:00007800:test-s1:1",
            "description": "Contact",
            "description_trans": "Contact",
            "properties": [{
                "iid":
                    1,
                "type":
                    "urn:miot-spec-v2:property:contact-state:0000007C:test-s1:1",
                "description":
                    "Contact State",
                "description_trans":
                    "Contact State",
                "format":
                    "bool",
                "access": ["read", "notify"],
                "unit":
                    None,
                "value_range":
                    None,
                "value_list": [
                    {
                        "value": False,
                        "description": "Open"
                    },
                    {
                        "value": True,
                        "description": "Closed"
                    },
                ],
            }],
            "events": [],
            "actions": [],
        }],
    })
    prop = instance.services[0].properties[0]
    prop.platform = "binary_sensor"

    entity = Sensor(miot_device=_mock_miot_device(), spec=prop)
    assert entity.entity_id == "sensor.xiaomi_test_contact_contact_state"


def test_temperature_uses_the_native_api() -> None:
    """The old names log a warning on 2026.11 and are removed in 2027.11."""
    assert "native_target_temperature" in (
        climate.FeatureTargetTemperature.__dict__)
    assert "native_current_temperature" in climate.FeatureTemperature.__dict__
    for name in ("native_current_temperature", "native_target_temperature"):
        assert name in water_heater.WaterHeater.__dict__
    for entity_cls in (climate.FeatureTargetTemperature,
                       climate.FeatureTemperature, water_heater.WaterHeater):
        for legacy in ("current_temperature", "target_temperature",
                       "temperature_unit"):
            assert legacy not in entity_cls.__dict__
    # Core itself must provide the native API, the minimum is 2026.11
    assert hasattr(ClimateEntity, "native_current_temperature")
    assert hasattr(WaterHeaterEntity, "native_current_temperature")


def test_device_tracker_overrides_no_deprecated_property() -> None:
    """Overriding location_name or battery_level logs a warning and stops
    working in 2027.7 (reported upstream in XiaoMi/ha_xiaomi_home#1877).
    Core checks the class's own __dict__ when the class is created; a
    location is an attribute here instead."""
    for cls in DeviceTracker.__mro__[:DeviceTracker.__mro__.index(
            TrackerEntity)]:
        for name in ("location_name", "_attr_location_name",
                     "battery_level", "_attr_battery_level"):
            assert name not in cls.__dict__, (cls, name)


@pytest.mark.asyncio
async def test_deleted_devices_are_looked_up_by_identifier() -> None:
    """async_get_device is deprecated (removed in 2027.8)."""
    registry = MagicMock()
    registry.async_get_device_by_identifier.return_value = SimpleNamespace(
        id="device1")
    miot_client = MagicMock()
    miot_client.miot_storage.load_user_config_async = AsyncMock(
        return_value={"devices_remove": ["123"]})
    miot_client.miot_storage.update_user_config_async = AsyncMock()

    with patch("custom_components.xiaomi_home.device_registry.async_get",
               return_value=registry):
        await xiaomi_home._async_remove_deleted_devices(
            MagicMock(), "entry1", {"uid": "u1", "cloud_server": "cn"},
            miot_client)

    registry.async_get_device_by_identifier.assert_called_once_with(
        (DOMAIN, "cn_123"), config_entry_id="entry1")
    registry.async_get_device.assert_not_called()
    registry.async_remove_device.assert_called_once_with(device_id="device1")


def test_doorbell_event_offers_and_fires_ring() -> None:
    """Doorbell event entities must use the standard ring event type."""
    instance = MIoTSpecInstance.load({
        "urn":
            "urn:miot-spec-v2:device:doorbell:0000A0A0:test-d1:1",
        "name":
            "doorbell",
        "description":
            "Doorbell",
        "description_trans":
            "Doorbell",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:doorbell:00007810:test-d1:1",
            "description": "Doorbell",
            "description_trans": "Doorbell",
            "properties": [],
            "events": [{
                "iid":
                    1,
                "type":
                    "urn:miot-spec-v2:event:doorbell-ring:00005032:test-d1:1",
                "description":
                    "Doorbell Ring",
                "description_trans":
                    "Doorbell Ring",
                "argument": [],
            }],
            "actions": [],
        }],
    })
    spec = instance.services[0].events[0]
    spec.platform = "event"
    spec.device_class = EventDeviceClass.DOORBELL

    entity = Event(miot_device=_mock_miot_device(), spec=spec)
    assert entity.event_types == [DoorbellEventType.RING]

    fired: list = []
    entity._trigger_event = (
        lambda event_type, event_attributes: fired.append(event_type))
    entity.on_event_occurred("Doorbell Ring", None)
    assert fired == [DoorbellEventType.RING]


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    "not json access_token=SECRET",
    '{"code": 1, "access_token": "SECRET"}',
    '{"code": 0, "result": {"access_token": "SECRET"}}',
])
async def test_oauth_token_errors_hide_response(body: str) -> None:
    """Token responses carry credentials and must not reach error text."""
    async def text() -> str:
        return body

    async def get(**kwargs):  # pylint: disable=unused-argument
        return SimpleNamespace(status=200, text=text)

    client = MIoTOauthClient.__new__(MIoTOauthClient)
    client._session = SimpleNamespace(get=get)
    client._oauth_host = "example.invalid"

    with pytest.raises(MIoTOauthError) as err:
        await client._MIoTOauthClient__get_token_async(data={})
    assert "SECRET" not in str(err.value)


@pytest.mark.parametrize("entity_cls", [Sensor, Text])
def test_long_string_value_kept_in_unrecorded_attribute(entity_cls) -> None:
    """The state is cut at 255 characters, the attribute keeps it all."""
    entity = entity_cls.__new__(entity_cls)
    long_value = "{" + "x" * 400 + "}"
    entity._value = long_value
    assert entity.extra_state_attributes == {"value": long_value}
    entity._value = "short"
    assert entity.extra_state_attributes is None
    # Large and frequently changing, keep it out of the recorder database
    assert "value" in entity_cls._Entity__combined_unrecorded_attributes


_ENTITY_PLATFORMS = (
    "binary_sensor", "button", "climate", "cover", "device_tracker", "event",
    "fan", "humidifier", "light", "media_player", "notify", "number",
    "select", "sensor", "switch", "text", "vacuum", "water_heater")
_ADD_REMOVE_METHODS = (
    "async_prepare_to_add_to_hass", "async_added_to_hass",
    "async_will_remove_from_hass")


def _integration_entity_classes() -> list[type]:
    for platform in _ENTITY_PLATFORMS:
        importlib.import_module(f"custom_components.xiaomi_home.{platform}")
    found, todo = set(), list(Entity.__subclasses__())
    while todo:
        cls = todo.pop()
        if cls in found:
            continue
        found.add(cls)
        todo.extend(cls.__subclasses__())
    return [cls for cls in found
            if cls.__module__.startswith("custom_components.xiaomi_home")]


def test_entity_classes_opt_in_to_in_place_entity_id_change() -> None:
    """Every entity must take the HA 2026.11 in-place entity_id change.

    Mirrors core's _entity_class_requires_readd: a class of ours that
    defines an add or remove hook is only covered when it, or a subclass of
    it, also defines async_entity_id_changed. Otherwise core removes and
    re-adds the entity on rename (deprecated, removed in 2027.11).
    """
    classes = _integration_entity_classes()
    assert len(classes) > 30
    for entity_cls in classes:
        mro = [cls for cls in entity_cls.__mro__
               if not cls.__module__.startswith("homeassistant.")]
        owners = [cls for cls in mro
                  if "async_entity_id_changed" in cls.__dict__]
        for cls in mro:
            if any(method in cls.__dict__ for method in _ADD_REMOVE_METHODS):
                assert any(issubclass(owner, cls) for owner in owners), (
                    f"{entity_cls.__name__}: {cls.__name__} defines an add "
                    "or remove hook without async_entity_id_changed")


@pytest.mark.parametrize("entity_cls, base_cls", [
    (Light, MIoTServiceEntity), (Sensor, MIoTPropertyEntity),
    (Event, MIoTEventEntity), (Button, MIoTActionEntity)])
def test_entity_id_changed_calls_base_class(entity_cls, base_cls) -> None:
    """The opt-in passes the call on, core moves its own bookkeeping there."""
    assert "async_entity_id_changed" in base_cls.__dict__
    entity = entity_cls.__new__(entity_cls)
    with patch.object(
            Entity, "async_entity_id_changed", create=True) as base_hook:
        entity.async_entity_id_changed("sensor.old_id")
    base_hook.assert_called_once_with("sensor.old_id")


def _home_assistant_imports() -> set[tuple[str, str, str]]:
    """(file, module, name) of what the integration and its tests import."""
    return {
        (path.name, node.module, alias.name)
        for path in (*Path("custom_components/xiaomi_home").rglob("*.py"),
                     *Path("tests").glob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("homeassistant")
        for alias in node.names}


def test_no_deprecated_constant_is_imported() -> None:
    """Each one logs warnings at every start that name this integration.

    Home Assistant 2027.1 deprecates the ATTR_* and SERVICE_* constants of
    the entity platforms in favour of enums, and removes them in 2028.2.
    The minimum version does not know that yet, so they are also found by
    name; other deprecations come from the installed version.
    """
    imports = _home_assistant_imports()
    assert len(imports) > 100
    deprecated = sorted(
        f"{file}: {module}.{name}" for file, module, name in imports
        if (module.startswith("homeassistant.components.")
            and name.startswith(("ATTR_", "SERVICE_")))
        or f"_DEPRECATED_{name}" in vars(importlib.import_module(module)))
    assert not deprecated


@pytest.mark.asyncio
async def test_entry_methods_return_none() -> None:
    """Home Assistant 2026.11 expects None; a boolean is only tolerated
    from custom integrations. The minimum core is 2026.11 for this reason."""
    with open("hacs.json", encoding="utf-8") as hacs_file:
        minimum = json.load(hacs_file)["homeassistant"]
    assert tuple(int(part) for part in minimum.split(".")[:2]) >= (2026, 11)

    miot_client = MagicMock()
    miot_client.deinit_async = AsyncMock()
    hass = MagicMock()
    hass.config_entries.async_unload_platforms_or_raise = AsyncMock()
    hass.data = {DOMAIN: {"miot_clients": {"entry1": miot_client}}}

    result = await async_unload_entry(hass, SimpleNamespace(entry_id="entry1"))

    assert result is None
    miot_client.deinit_async.assert_awaited_once()
    assert hass.data[DOMAIN] == {"miot_clients": {}}
    for method in (async_setup_entry, async_unload_entry, async_remove_entry):
        assert inspect.signature(method).return_annotation is None


@pytest.mark.asyncio
async def test_failed_platform_unload_keeps_the_client() -> None:
    """Reporting success here left entities on a dead client, and the next
    reload failed with "already been setup" until Home Assistant restarted."""
    miot_client = MagicMock()
    miot_client.deinit_async = AsyncMock()
    hass = MagicMock()
    hass.config_entries.async_unload_platforms_or_raise = AsyncMock(
        side_effect=ConfigEntryError("unload_platforms_failed"))
    hass.data = {DOMAIN: {"miot_clients": {"entry1": miot_client}}}

    with pytest.raises(ConfigEntryError):
        await async_unload_entry(hass, SimpleNamespace(entry_id="entry1"))

    miot_client.deinit_async.assert_not_awaited()
    assert hass.data[DOMAIN]["miot_clients"] == {"entry1": miot_client}


def test_manifest_lists_the_integrations_the_flows_use() -> None:
    """The OAuth redirect is a webhook; its HTTP view is only registered by
    the webhook integration's own setup, which default_config does not
    always load."""
    with open("custom_components/xiaomi_home/manifest.json",
              encoding="utf-8") as manifest_file:
        dependencies = json.load(manifest_file)["dependencies"]
    for used in ("http", "webhook", "zeroconf"):
        assert used in dependencies


def test_manifest_has_no_unused_dependencies() -> None:
    """ffmpeg, construct and numpy were listed since the first upstream
    commit but never used; ffmpeg made Home Assistant set up its ffmpeg
    integration and run ffmpeg at startup."""
    with open("custom_components/xiaomi_home/manifest.json",
              encoding="utf-8") as manifest_file:
        manifest = json.load(manifest_file)
    assert "ffmpeg" not in manifest["dependencies"]
    assert not [r for r in manifest["requirements"]
                if r.startswith(("construct", "numpy"))]
