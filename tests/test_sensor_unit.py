"""Unit tests for the default unit of sensors without a spec unit."""
import os
import subprocess
import sys
from typing import Optional
from unittest.mock import MagicMock

import pytest
from homeassistant.components.sensor import SensorDeviceClass

from custom_components.xiaomi_home.miot.miot_device import MIoTDevice
from custom_components.xiaomi_home.miot.miot_spec import MIoTSpecInstance
from custom_components.xiaomi_home.sensor import Sensor, _default_unit


@pytest.mark.parametrize("device_class,unit", [
    (SensorDeviceClass.DURATION, "s"),
    (SensorDeviceClass.TEMPERATURE, "°C"),
    (SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS, "μg/m³"),
    (SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS_PARTS, "ppb"),
    (SensorDeviceClass.MOISTURE, "%"),
    (SensorDeviceClass.AQI, None),
    (None, None),
])
def test_default_unit(device_class, unit) -> None:
    assert _default_unit(device_class) == unit


def test_default_unit_does_not_depend_on_the_hash_seed() -> None:
    """list(set)[0] gave d, h, ms or s for a duration depending on
    PYTHONHASHSEED, so the unit changed between restarts."""
    code = (
        "from homeassistant.components.sensor import SensorDeviceClass as D\n"
        "from custom_components.xiaomi_home.sensor import _default_unit\n"
        "print([_default_unit(d) for d in D])")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    outputs = {
        subprocess.run(
            [sys.executable, "-c", code], cwd=root, check=True,
            capture_output=True, text=True,
            env={**os.environ, "PYTHONHASHSEED": str(seed),
                 "PYTHONPATH": root}).stdout
        for seed in (1, 2, 3, 4)}
    assert len(outputs) == 1


def _sensor(
    name: str, format_: str, unit: Optional[str],
    range_: Optional[dict] = None, value_list: Optional[list] = None
) -> Sensor:
    """The sensor of a device whose only property is read-only."""
    text = {"description": name, "description_trans": name}
    spec = MIoTSpecInstance.load({
        "urn": "urn:miot-spec-v2:device:air-purifier:0000A007:xiaomi-ua3:2",
        "name": "air-purifier", **text,
        "services": [{
            "iid": 3, "name": "environment", **text,
            "type": "urn:miot-spec-v2:service:environment:0000780A:"
                    "xiaomi-ua3:1",
            "properties": [{
                "iid": 9, "name": name, **text,
                "type": f"urn:miot-spec-v2:property:{name}:00000065:"
                        "xiaomi-ua3:1",
                "format": format_, "access": ["read", "notify"],
                "unit": unit, "value_range": range_, "value_list": value_list,
                "precision": 0}],
            "events": [], "actions": []}]})
    miot_client = MagicMock()
    miot_client.area_name_rule = "none"
    device = MIoTDevice(
        miot_client=miot_client,
        device_info={"did": "123456", "name": "Purifier",
                     "model": "xiaomi.airp.ua3"},
        spec_instance=spec)
    device.spec_transform()
    return Sensor(miot_device=device, spec=device.prop_list["sensor"][0])


def _tvoc_sensor(format_: str, unit: Optional[str], range_: dict) -> Sensor:
    return _sensor("tvoc-density", format_, unit, range_)


def test_tvoc_without_a_unit_is_in_micrograms() -> None:
    """xiaomi.airp.ua3 reports 21 for 21 ug/m3 and its spec has no unit; in
    mg/m3 it was 1000 times too high (XiaoMi/ha_xiaomi_home#1909)."""
    sensor = _tvoc_sensor("uint8", None, {"min": 0, "max": 100, "step": 1})
    assert sensor.device_class == SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS
    assert sensor.native_unit_of_measurement == "μg/m³"


def test_tvoc_keeps_the_unit_of_its_spec() -> None:
    sensor = _tvoc_sensor("float", "mg/m3", {"min": 0, "max": 1, "step": 0.1})
    assert sensor.native_unit_of_measurement == "mg/m³"


def test_text_with_a_unit_shows_its_value() -> None:
    """The Xiaomi air conditioners report '40-70' as humidity-range, and their
    specs give this text the unit percentage. Home Assistant takes a sensor
    with a unit for a number and raised, so the sensor never got a value
    (XiaoMi/ha_xiaomi_home#1685)."""
    sensor = _sensor("humidity-range", "string", "percentage")
    sensor.hass = MagicMock()
    sensor._value = "40-70"  # pylint: disable=protected-access

    assert sensor.state == "40-70"
    assert sensor.unit_of_measurement is None


def test_number_keeps_the_unit_of_its_spec() -> None:
    sensor = _sensor("humidity-range", "uint8", "percentage",
                     {"min": 0, "max": 100, "step": 1})
    sensor.hass = MagicMock()
    sensor._value = 55  # pylint: disable=protected-access

    assert sensor.state == 55
    assert sensor.unit_of_measurement == "%"
