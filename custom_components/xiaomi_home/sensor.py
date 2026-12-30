# -*- coding: utf-8 -*-
"""
Sensor entities for Xiaomi Home.
"""
import logging
from typing import Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.components.sensor import DEVICE_CLASS_UNITS
from homeassistant.const import (
    EntityCategory, UnitOfDensity, UnitOfTemperature, UnitOfTime)

from .data import XiaomiHomeConfigEntry
from .miot.miot_device import MIoTDevice, MIoTPropertyEntity
from .miot.miot_spec import MIoTSpecProperty

_LOGGER = logging.getLogger(__name__)

# Commands and polls go to the cloud, the gateway or the device on their
# own; Home Assistant does not need to serialise them
PARALLEL_UPDATES = 0

# Units for device classes whose MIoT properties come without one. MIoT gives
# durations in seconds. A TVOC density without a unit is a whole number, mostly
# 0 to 100, which only makes sense in ug/m3: the specs in mg/m3 name that unit
# and use fractions (XiaoMi/ha_xiaomi_home#1909). Other classes take their first
# unit in sorted order, so the unit stays the same across restarts (a set has
# no stable order).
_DEFAULT_UNITS: dict[SensorDeviceClass, str] = {
    SensorDeviceClass.DURATION: UnitOfTime.SECONDS,
    SensorDeviceClass.TEMPERATURE: UnitOfTemperature.CELSIUS,
    SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS:
        UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
}


def _default_unit(device_class: Optional[SensorDeviceClass]) -> Optional[str]:
    """Return a stable default unit for a device class."""
    if device_class in _DEFAULT_UNITS:
        return _DEFAULT_UNITS[device_class]
    units = DEVICE_CLASS_UNITS.get(device_class)  # type: ignore[arg-type]
    if not units:
        return None
    return sorted(units, key=str)[0]


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: XiaomiHomeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up a config entry."""
    # pylint: disable=unused-argument
    device_list: list[MIoTDevice] = config_entry.runtime_data.devices

    # Flatten nested loop using list comprehension for better performance
    new_entities = [
        Sensor(miot_device=miot_device, spec=prop)
        for miot_device in device_list
        for prop in miot_device.prop_list.get('sensor', [])
    ]

    # Handle logic to display Binary Sensor as generic text Sensor
    new_entities.extend([
        Sensor(miot_device=miot_device, spec=prop)
        for miot_device in device_list
        if miot_device.miot_client.display_binary_text
        for prop in miot_device.prop_list.get('binary_sensor', [])
        if prop.value_list
    ])

    # Add Control Path diagnostic sensor
    new_entities.extend([
        MIoTControlPathSensor(miot_device=miot_device,
                              entry_id=config_entry.entry_id)
        for miot_device in device_list
    ])

    # Add IP Address diagnostic sensor
    new_entities.extend([
        MIoTIPAddressSensor(miot_device=miot_device,
                            entry_id=config_entry.entry_id)
        for miot_device in device_list
        if miot_device.is_lan_capable
    ])

    if new_entities:
        async_add_entities(new_entities)


class Sensor(MIoTPropertyEntity, SensorEntity):
    """Sensor entities for Xiaomi Home."""
    # The full value of long strings can be large and changes often
    _unrecorded_attributes = frozenset({'value'})

    def __init__(self, miot_device: MIoTDevice, spec: MIoTSpecProperty) -> None:
        """Initialize the Sensor."""
        # Binary sensor properties can also be shown here, so pin the domain
        super().__init__(miot_device=miot_device, spec=spec, ha_domain='sensor')
        self._attr_device_class = spec.device_class

        # Pre-build O(1) reverse lookup dict, and force str conversion to
        # prevent int/str mismatch
        self._val_desc_map = {}
        if spec.value_list:
            self._val_desc_map = {
                str(item.value): item.description
                for item in spec.value_list.items
            }

        # Set unit
        if spec.device_class == SensorDeviceClass.ENUM:
            pass
        elif spec.value_list:
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = spec.value_list.descriptions
        elif spec.format_ == str:
            # No unit, even if the spec has one: Home Assistant takes a sensor
            # with a unit for a number and refuses a text such as '40-70'
            pass
        else:
            if spec.external_unit:
                self._attr_native_unit_of_measurement = spec.external_unit
            else:
                # device_class is not empty but unit is empty.
                # Set the default unit according to device_class.
                self._attr_native_unit_of_measurement = _default_unit(
                    self._attr_device_class)

            # Set suggested precision
            if spec.format_ == float:
                self._attr_suggested_display_precision = spec.precision
            # Set state_class
            if spec.state_class:
                self._attr_state_class = spec.state_class

        # Set icon
        if spec.icon and not self.device_class:
            self._attr_icon = spec.icon

    @property
    def native_value(self) -> Any:
        """Return the current value of the sensor."""
        # Guard against uninitialized device states
        if self._value is None:
            return None

        if self._value_range and isinstance(self._value, (int, float)):
            if (
                self._value < self._value_range.min_
                or self._value > self._value_range.max_
            ):
                _LOGGER.debug(
                    '%s, data exception, out of range, %s, %s',
                    self.entity_id, self._value, self._value_range)
                return None

        if self._value_list:
            str_val = str(self._value)
            # O(1) dictionary lookup
            if str_val in self._val_desc_map:
                return self._val_desc_map[str_val]

            # Fix Enum error caused by undefined options:
            # If device reports an undocumented value (e.g. 0), dynamically add
            # it to _attr_options
            opts = self._attr_options or []
            if str_val not in opts:
                if len(opts) > 64:
                    _LOGGER.warning(
                        'Device returned too many undocumented values for %s. '
                        "Ignoring '%s'.",
                        self.entity_id, str_val)
                else:
                    self._attr_options = list(opts) + [str_val]
                    _LOGGER.debug(
                        "Device returned undocumented value '%s' for %s. "
                        'Dynamically added to Enum options.',
                        str_val, self.entity_id)

            return str_val

        if isinstance(self._value, str):
            return self._value[:255]

        return self._value

    @property
    def extra_state_attributes(self) -> Optional[dict[str, Any]]:
        """Return the untruncated value when the state has to cut it."""
        if isinstance(self._value, str) and len(self._value) > 255:
            return {'value': self._value}
        return None


class MIoTControlPathSensor(SensorEntity):
    """Diagnostic sensor to display the current control path of the device."""

    def __init__(self, miot_device: MIoTDevice, entry_id: str) -> None:
        self.miot_device = miot_device
        self._attr_unique_id = f'{entry_id}_{miot_device.did}_control_path'
        self._attr_translation_key = 'control_path'
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_entity_registry_enabled_default = False
        self._attr_has_entity_name = True
        self._attr_should_poll = True
        self.entity_id = f'sensor.{miot_device.entity_id_prefix}_control_path'

    @property
    def device_info(self):
        return self.miot_device.device_info

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str:
        if self.miot_device and self.miot_device.miot_client:
            return self.miot_device.miot_client.get_device_control_path(
                self.miot_device.did)
        return 'Unknown'

class MIoTIPAddressSensor(SensorEntity):
    """Diagnostic sensor to display the local IP address of the device."""

    def __init__(self, miot_device: MIoTDevice, entry_id: str) -> None:
        self.miot_device = miot_device
        self._attr_unique_id = f'{entry_id}_{miot_device.did}_ip_address'
        self._attr_translation_key = 'ip_address'
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_entity_registry_enabled_default = False
        self._attr_has_entity_name = True
        self._attr_should_poll = True
        self.entity_id = f'sensor.{miot_device.entity_id_prefix}_ip_address'

    @property
    def device_info(self):
        return self.miot_device.device_info

    @property
    def available(self) -> bool:
        return self.miot_device.online

    @property
    def native_value(self) -> str:
        return self.miot_device.local_ip or 'Unknown'
