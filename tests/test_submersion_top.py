"""The water sensor xiaomi.flood.oh83w has a bottom and a top probe."""
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass

from custom_components.xiaomi_home.binary_sensor import BinarySensor
from custom_components.xiaomi_home.miot.miot_device import MIoTDevice
from custom_components.xiaomi_home.sensor import Sensor

from .test_spec_cache import _parser

_URN = 'urn:miot-spec-v2:device:submersion-sensor:0000A024:xiaomi-oh83w:1'


def _type(kind: str, name: str, code: str) -> str:
    return f'urn:miot-spec-v2:{kind}:{name}:{code}:xiaomi-oh83w:1'


def _spec(urn: str) -> dict:
    """The two probes, as in the released spec."""
    return {'type': urn, 'description': 'Submersion Sensor', 'services': [{
        'iid': 2, 'type': _type('service', 'submersion-sensor', '00007830'),
        'description': 'Submersion Sensor',
        'properties': [{
            'iid': 1006,
            'type': _type('property', 'submersion-state', '0000007E'),
            'description': 'Submersion State', 'format': 'bool',
            'access': ['read', 'notify'],
        }, {
            'iid': 1123,
            'type': _type('property', 'submersion-state-top', '0000055A'),
            'description': 'Submersion State Top', 'format': 'bool',
            'access': ['read', 'notify']}],
    }]}


async def _device() -> MIoTDevice:
    parser, _ = await _parser(AsyncMock(side_effect=_spec))
    miot_client = MagicMock()
    miot_client.area_name_rule = 'none'
    device = MIoTDevice(
        miot_client=miot_client,
        device_info={'did': '123456', 'name': 'Flood',
                     'model': 'xiaomi.flood.oh83w'},
        spec_instance=await parser.parse(_URN))
    device.spec_transform()
    return device


@pytest.mark.asyncio
async def test_both_probes_are_moisture_sensors() -> None:
    """The top probe was a binary sensor without a device class."""
    device = await _device()
    entities = [BinarySensor(miot_device=device, spec=prop)
                for prop in device.prop_list['binary_sensor']]

    assert [entity.spec.name for entity in entities] == [
        'submersion-state', 'submersion-state-top']
    assert [entity.device_class for entity in entities] == [
        BinarySensorDeviceClass.MOISTURE] * 2
    assert len({entity.unique_id for entity in entities}) == 2


@pytest.mark.asyncio
async def test_text_mode_stays_an_enum() -> None:
    """Moisture is also a sensor class, but one that needs a number."""
    device = await _device()
    for prop in device.prop_list['binary_sensor']:
        entity = Sensor(miot_device=device, spec=prop)
        assert entity.device_class == SensorDeviceClass.ENUM
        assert entity.native_unit_of_measurement is None
