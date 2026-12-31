# -*- coding: utf-8 -*-
"""
Climate entities for Xiaomi Home.
"""
from decimal import Decimal
import logging
from typing import Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.const import UnitOfTemperature
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.components.climate import (
    FAN_ON, FAN_OFF, SWING_OFF, SWING_BOTH, SWING_VERTICAL, SWING_HORIZONTAL,
    HVACMode, HVACAction, ClimateEntity, ClimateEntityFeature,
    ClimateServiceArgument)

from .data import XiaomiHomeConfigEntry
from .miot.miot_device import MIoTDevice, MIoTServiceEntity, MIoTEntityData
from .miot.miot_spec import MIoTSpecProperty

_LOGGER = logging.getLogger(__name__)

# Commands and polls go to the cloud, the gateway or the device on their
# own; Home Assistant does not need to serialise them
PARALLEL_UPDATES = 0


async def async_setup_entry(
        hass: HomeAssistant, config_entry: XiaomiHomeConfigEntry,
        async_add_entities: AddEntitiesCallback) -> None:
    """Set up a config entry."""
    # pylint: disable=unused-argument
    device_list: list[MIoTDevice] = config_entry.runtime_data.devices

    new_entities = []

    # Optimized: Flatten repeated loop structures using mapping table, enhancing
    # readability and extensibility
    mapping = [
        ('air-conditioner', AirConditioner),
        ('heater', Heater),
        ('bath-heater', PtcBathHeater),
        ('thermostat', Thermostat),
        ('electric-blanket', ElectricBlanket)
    ]

    for miot_device in device_list:
        for key, entity_class in mapping:
            for data in miot_device.entity_list.get(key, []):
                data.platform = 'climate'
                new_entities.append(
                    entity_class(miot_device=miot_device, entity_data=data))

    if new_entities:
        async_add_entities(new_entities)


class FeatureOnOff(MIoTServiceEntity, ClimateEntity):
    """TURN_ON and TURN_OFF feature of the climate entity."""
    _prop_on: Optional[MIoTSpecProperty]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_on = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)

    def _init_on_off(self, service_name: str, prop_name: str) -> None:
        """Initialize the on_off feature."""
        if prop := self.entity_data.get_prop(prop_name, service_name):
            if prop.format_ != bool:
                _LOGGER.error('wrong format %s %s, %s', service_name,
                              prop_name, self.entity_id)
                return
            self._attr_supported_features |= ClimateEntityFeature.TURN_ON
            self._attr_supported_features |= ClimateEntityFeature.TURN_OFF
            self._prop_on = prop

    async def async_turn_on(self) -> None:
        """Turn on."""
        await self.set_property_async(prop=self._prop_on, value=True)

    async def async_turn_off(self) -> None:
        """Turn off."""
        await self.set_property_async(prop=self._prop_on, value=False)


class FeatureTargetTemperature(MIoTServiceEntity, ClimateEntity):
    """TARGET_TEMPERATURE feature of the climate entity."""
    _prop_target_temp: Optional[MIoTSpecProperty]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_target_temp = None
        temperature_unit = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        # properties
        if prop := entity_data.get_prop('target-temperature'):
            if not prop.value_range:
                _LOGGER.error(
                    'invalid target-temperature value_range format, %s',
                    self.entity_id)
            else:
                self._attr_min_temp = prop.value_range.min_
                self._attr_max_temp = prop.value_range.max_
                self._attr_target_temperature_step = prop.value_range.step
                temperature_unit = prop.external_unit
                self._attr_supported_features |= (
                    ClimateEntityFeature.TARGET_TEMPERATURE)
                self._prop_target_temp = prop
        # temperature_unit is required by the climate entity
        self._attr_native_temperature_unit = (
            temperature_unit or UnitOfTemperature.CELSIUS)

    async def async_set_temperature(self, **kwargs):
        """Set the target temperature."""
        # climate.set_temperature may carry a mode, which core leaves to us
        hvac_mode = kwargs.get(ClimateServiceArgument.HVAC_MODE)
        if hvac_mode is not None:
            await self.async_set_hvac_mode(hvac_mode)
        if ClimateServiceArgument.TEMPERATURE in kwargs:
            temp = kwargs[ClimateServiceArgument.TEMPERATURE]
            if temp > self._attr_max_temp:
                temp = self._attr_max_temp
            elif temp < self._attr_min_temp:
                temp = self._attr_min_temp

            await self.set_property_async(prop=self._prop_target_temp,
                                          value=temp)

    @property
    def native_target_temperature(self) -> Optional[float]:
        """The current target temperature."""
        return (self.get_prop_value(
            prop=self._prop_target_temp) if self._prop_target_temp else None)


class FeaturePresetMode(MIoTServiceEntity, ClimateEntity):
    """PRESET_MODE feature of the climate entity."""
    _prop_mode: Optional[MIoTSpecProperty]
    _mode_map: Optional[dict[int, str]]
    _mode_reverse_map: dict[str, int]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_mode = None
        self._mode_map = None
        self._mode_reverse_map = {}

        super().__init__(miot_device=miot_device, entity_data=entity_data)

    def _init_preset_modes(self, service_name: str, prop_name: str) -> None:
        """Initialize the preset modes."""
        if prop := self.entity_data.get_prop(prop_name, service_name):
            if not prop.value_list:
                _LOGGER.error('invalid %s %s value_list, %s', service_name,
                              prop_name, self.entity_id)
                return
            self._mode_map = prop.value_list.to_map()
            # Optimized: Pre-build O(1) lookup dictionary
            self._mode_reverse_map = {v: k for k, v in self._mode_map.items()}
            self._attr_preset_modes = prop.value_list.descriptions
            self._attr_supported_features |= (
                ClimateEntityFeature.PRESET_MODE)
            self._prop_mode = prop

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the preset mode."""
        mode_val = self._mode_reverse_map.get(preset_mode)
        if mode_val is not None:
            await self.set_property_async(self._prop_mode, value=mode_val)

    @property
    def preset_mode(self) -> Optional[str]:
        """The current preset mode."""
        if not self._prop_mode or not self._mode_map:
            return None
        val = self.get_prop_value(prop=self._prop_mode)
        return self._mode_map.get(val) if val is not None else None


class FeatureFanMode(MIoTServiceEntity, ClimateEntity):
    """FAN_MODE feature of the climate entity."""
    _prop_fan_on: Optional[MIoTSpecProperty]
    _prop_fan_level: Optional[MIoTSpecProperty]
    _fan_mode_map: Optional[dict[int, str]]
    _fan_mode_reverse_map: dict[str, int]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_fan_on = None
        self._prop_fan_level = None
        self._fan_mode_map = None
        self._fan_mode_reverse_map = {}
        self._attr_fan_modes = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        # properties
        if prop := entity_data.get_prop('fan-level',
                                        'fan-control') or entity_data.get_prop(
                                            'fan-level', 'thermostat'):
            if prop.value_list:
                self._fan_mode_map = prop.value_list.to_map()
            elif prop.value_range:
                self._fan_mode_map = self.__fan_mode_map_from_range(prop)
            if not self._fan_mode_map:
                _LOGGER.error('invalid fan-level specification, %s',
                              self.entity_id)
            else:
                # Optimized: Pre-build O(1) lookup dictionary
                self._fan_mode_reverse_map = {
                    v: k for k, v in self._fan_mode_map.items()
                }
                self._attr_fan_modes = list(self._fan_mode_map.values())
                self._attr_supported_features |= ClimateEntityFeature.FAN_MODE
                self._prop_fan_level = prop

        if prop := entity_data.get_prop('on', 'fan-control'):
            self._prop_fan_on = prop
            self._attr_supported_features |= ClimateEntityFeature.FAN_MODE

        if self._prop_fan_on:
            if self._attr_fan_modes is None:
                self._attr_fan_modes = [FAN_ON, FAN_OFF]
            else:
                self._attr_fan_modes.append(FAN_OFF)

    @staticmethod
    def __fan_mode_map_from_range(prop: MIoTSpecProperty) -> dict[Any, str]:
        """Map each step of a fan-level value range to a fan mode name."""
        value_range = prop.value_range
        if (value_range is None or value_range.step <= 0
                or value_range.max_ < value_range.min_):
            return {}
        # Count the steps in decimal, so a float endpoint is not dropped.
        count = int((Decimal(str(value_range.max_)) -
                     Decimal(str(value_range.min_))) /
                    Decimal(str(value_range.step))) + 1
        values = [
            prop.value_precision(value_range.min_ + i * value_range.step)
            for i in range(count)]
        return {value: str(value) for value in values}

    async def async_set_fan_mode(self, fan_mode):
        """Set the target fan mode."""
        if fan_mode == FAN_OFF:
            await self.set_property_async(prop=self._prop_fan_on, value=False)
            return
        if fan_mode == FAN_ON:
            await self.set_property_async(prop=self._prop_fan_on, value=True)
            return

        mode_value = self._fan_mode_reverse_map.get(fan_mode)
        if (mode_value is not None and self._prop_fan_on
                and not self.get_prop_value(prop=self._prop_fan_on)):
            # A level set while the fan is off would not start it
            await self.set_property_async(prop=self._prop_fan_on, value=True)
        if mode_value is None or not await self.set_property_async(
                prop=self._prop_fan_level, value=mode_value):
            raise HomeAssistantError(
                f'set climate prop.fan_mode failed, {fan_mode}, '
                f'{self.entity_id}')

    @property
    def fan_mode(self) -> Optional[str]:
        """The current fan mode."""
        if self._prop_fan_level is None and self._prop_fan_on is None:
            return None
        if self._prop_fan_level is None and self._prop_fan_on:
            is_on = self.get_prop_value(prop=self._prop_fan_on)
            if is_on is None:
                return None
            return FAN_ON if is_on else FAN_OFF
        fan_on = (self.get_prop_value(prop=self._prop_fan_on)
                  if self._prop_fan_on else None)
        if fan_on is not None and not fan_on:
            # The level keeps its value while the fan is off
            return FAN_OFF

        val = self.get_prop_value(prop=self._prop_fan_level)
        return self._fan_mode_map.get(val) if (self._fan_mode_map and
                                               val is not None) else None


class FeatureSwingMode(MIoTServiceEntity, ClimateEntity):
    """SWING_MODE feature of the climate entity."""
    _prop_horizontal_swing: Optional[MIoTSpecProperty]
    _prop_vertical_swing: Optional[MIoTSpecProperty]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_horizontal_swing = None
        self._prop_vertical_swing = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        # properties
        swing_modes = []
        if prop := entity_data.get_prop('horizontal-swing'):
            swing_modes.append(SWING_HORIZONTAL)
            self._prop_horizontal_swing = prop
        if prop := entity_data.get_prop('vertical-swing'):
            swing_modes.append(SWING_VERTICAL)
            self._prop_vertical_swing = prop
        # swing modes
        if SWING_HORIZONTAL in swing_modes and SWING_VERTICAL in swing_modes:
            swing_modes.append(SWING_BOTH)
        if swing_modes:
            swing_modes.insert(0, SWING_OFF)
            self._attr_supported_features |= ClimateEntityFeature.SWING_MODE
            self._attr_swing_modes = swing_modes

    async def async_set_swing_mode(self, swing_mode):
        """Set the target swing operation."""
        if swing_mode == SWING_BOTH:
            await self.set_property_async(prop=self._prop_horizontal_swing,
                                          value=True)
            await self.set_property_async(prop=self._prop_vertical_swing,
                                          value=True)
        elif swing_mode == SWING_HORIZONTAL:
            if self._prop_vertical_swing:
                await self.set_property_async(prop=self._prop_vertical_swing,
                                              value=False)
            await self.set_property_async(prop=self._prop_horizontal_swing,
                                          value=True)
        elif swing_mode == SWING_VERTICAL:
            if self._prop_horizontal_swing:
                await self.set_property_async(prop=self._prop_horizontal_swing,
                                              value=False)
            await self.set_property_async(prop=self._prop_vertical_swing,
                                          value=True)
        elif swing_mode == SWING_OFF:
            if self._prop_horizontal_swing:
                await self.set_property_async(prop=self._prop_horizontal_swing,
                                              value=False)
            if self._prop_vertical_swing:
                await self.set_property_async(prop=self._prop_vertical_swing,
                                              value=False)
        else:
            raise HomeAssistantError(
                f'unknown swing_mode, {swing_mode}, {self.entity_id}')

    @property
    def swing_mode(self) -> Optional[str]:
        """The current swing mode of the fan."""
        if (self._prop_horizontal_swing is None and
                self._prop_vertical_swing is None):
            return None

        horizontal: bool = (self.get_prop_value(
            prop=self._prop_horizontal_swing)
                            if self._prop_horizontal_swing else False)
        vertical: bool = (self.get_prop_value(prop=self._prop_vertical_swing)
                          if self._prop_vertical_swing else False)

        if horizontal and vertical:
            return SWING_BOTH
        elif horizontal:
            return SWING_HORIZONTAL
        elif vertical:
            return SWING_VERTICAL
        else:
            return SWING_OFF


class FeatureTemperature(MIoTServiceEntity, ClimateEntity):
    """Temperature of the climate entity."""
    _prop_env_temperature: Optional[MIoTSpecProperty]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_env_temperature = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        # properties
        if prop := entity_data.get_prop('temperature'):
            self._prop_env_temperature = prop

    @property
    def native_current_temperature(self) -> Optional[float]:
        """The current environment temperature."""
        return (self.get_prop_value(prop=self._prop_env_temperature)
                if self._prop_env_temperature else None)


class FeatureHumidity(MIoTServiceEntity, ClimateEntity):
    """Humidity of the climate entity."""
    _prop_env_humidity: Optional[MIoTSpecProperty]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_env_humidity = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        # properties
        if prop := entity_data.get_prop('relative-humidity'):
            self._prop_env_humidity = prop

    @property
    def current_humidity(self) -> Optional[float]:
        """The current environment humidity."""
        return (self.get_prop_value(
            prop=self._prop_env_humidity) if self._prop_env_humidity else None)


class FeatureTargetHumidity(MIoTServiceEntity, ClimateEntity):
    """TARGET_HUMIDITY feature of the climate entity."""
    _prop_target_humidity: Optional[MIoTSpecProperty]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the feature class."""
        self._prop_target_humidity = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        # properties
        if prop := entity_data.get_prop('target-humidity'):
            if not prop.value_range:
                _LOGGER.error(
                    'invalid target-humidity value_range format, %s',
                    self.entity_id)
            else:
                self._attr_min_humidity = prop.value_range.min_
                self._attr_max_humidity = prop.value_range.max_
                self._attr_supported_features |= (
                    ClimateEntityFeature.TARGET_HUMIDITY)
                self._prop_target_humidity = prop

    async def async_set_humidity(self, humidity):
        """Set the target humidity."""
        if humidity > self._attr_max_humidity:
            humidity = self._attr_max_humidity
        elif humidity < self._attr_min_humidity:
            humidity = self._attr_min_humidity
        await self.set_property_async(prop=self._prop_target_humidity,
                                      value=humidity)

    @property
    def target_humidity(self) -> Optional[int]:
        """The current target humidity."""
        return (self.get_prop_value(prop=self._prop_target_humidity)
                if self._prop_target_humidity else None)


class Heater(FeatureOnOff, FeatureTargetTemperature, FeatureTemperature,
             FeatureHumidity, FeaturePresetMode):
    """Heater"""

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the heater."""
        super().__init__(miot_device=miot_device, entity_data=entity_data)

        self._attr_icon = 'mdi:radiator'
        # hvac modes
        self._attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
        # on/off
        self._init_on_off('heater', 'on')
        # preset modes
        self._init_preset_modes('heater', 'heat-level')

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the target hvac mode."""
        await self.set_property_async(
            prop=self._prop_on,
            value=False if hvac_mode == HVACMode.OFF else True)

    @property
    def hvac_mode(self) -> Optional[HVACMode]:
        """The current hvac mode."""
        is_on = self.get_prop_value(prop=self._prop_on)
        # Optimized: Guard unprepared devices to prevent returning incorrect OFF
        # state
        if is_on is None:
            return None
        return HVACMode.HEAT if is_on else HVACMode.OFF

    @property
    def hvac_action(self) -> Optional[HVACAction]:
        """The current hvac action."""
        if self.hvac_mode is None:
            return None
        if self.hvac_mode == HVACMode.HEAT:
            return HVACAction.HEATING
        return HVACAction.OFF


class AirConditioner(FeatureOnOff, FeatureTargetTemperature,
                     FeatureTargetHumidity, FeatureTemperature, FeatureHumidity,
                     FeatureFanMode, FeatureSwingMode):
    """Air conditioner"""
    _prop_mode: Optional[MIoTSpecProperty]
    _hvac_mode_map: Optional[dict[int, HVACMode]]
    _hvac_mode_reverse_map: dict[HVACMode, int]
    _prop_ac_state: Optional[MIoTSpecProperty]
    _value_ac_state: Optional[dict[str, int]]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the air conditioner."""
        self._prop_mode = None
        self._hvac_mode_map = None
        self._hvac_mode_reverse_map = {}
        self._prop_ac_state = None
        self._value_ac_state = None

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        self._attr_icon = 'mdi:air-conditioner'
        # on/off
        self._init_on_off('air-conditioner', 'on')
        # hvac modes
        self._attr_hvac_modes = None
        if prop := entity_data.get_prop('mode', 'air-conditioner'):
            if not prop.value_list:
                _LOGGER.error('invalid mode value_list, %s', self.entity_id)
            else:
                self._hvac_mode_map = {}
                for item in prop.value_list.items:
                    if item.name in {'off', 'idle'}:
                        self._hvac_mode_map[item.value] = HVACMode.OFF
                    elif item.name in {'auto'}:
                        self._hvac_mode_map[item.value] = HVACMode.AUTO
                    elif item.name in {'cool'}:
                        self._hvac_mode_map[item.value] = HVACMode.COOL
                    elif item.name in {'dry'}:
                        self._hvac_mode_map[item.value] = HVACMode.DRY
                    elif item.name in {'heat'}:
                        self._hvac_mode_map[item.value] = HVACMode.HEAT
                    elif item.name in {'fan'}:
                        self._hvac_mode_map[item.value] = HVACMode.FAN_ONLY
                    elif item.name in {'heat_cool'}:
                        self._hvac_mode_map[item.value] = HVACMode.HEAT_COOL

                # Optimized: Pre-build O(1) lookup dictionary
                self._hvac_mode_reverse_map = {
                    v: k for k, v in self._hvac_mode_map.items()
                }
                # 'off' and 'idle' both map to OFF: list each mode once
                self._attr_hvac_modes = list(
                    dict.fromkeys(self._hvac_mode_map.values()))
                self._prop_mode = prop

        if prop := entity_data.get_prop('ac-state'):
            self._prop_ac_state = prop
            self._value_ac_state = {}
            self.sub_prop_changed(prop=prop,
                                  handler=self.__ac_state_changed)

        if self._attr_hvac_modes is None:
            self._attr_hvac_modes = [HVACMode.OFF]
        elif HVACMode.OFF not in self._attr_hvac_modes:
            self._attr_hvac_modes.append(HVACMode.OFF)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the target hvac mode."""
        # set the device off
        if hvac_mode == HVACMode.OFF:
            if not await self.set_property_async(prop=self._prop_on,
                                                 value=False):
                raise HomeAssistantError(
                    f'set climate prop.on failed, {hvac_mode}, {self.entity_id}'
                )
            return

        # set the device on
        if self.get_prop_value(prop=self._prop_on) is not True:
            await self.set_property_async(prop=self._prop_on,
                                          value=True,
                                          write_ha_state=False)

        # set mode
        if self._prop_mode is None:
            return

        # Optimized: Replace O(N) get_map_key scan
        mode_value = self._hvac_mode_reverse_map.get(hvac_mode)
        if mode_value is None or not await self.set_property_async(
                prop=self._prop_mode, value=mode_value):
            raise HomeAssistantError(
                f'set climate prop.mode failed, {hvac_mode}, {self.entity_id}')

    @property
    def hvac_mode(self) -> Optional[HVACMode]:
        """The current hvac mode."""
        is_on = self.get_prop_value(prop=self._prop_on)
        if is_on is None:
            return None
        if is_on is False:
            return HVACMode.OFF

        if not self._prop_mode or not self._hvac_mode_map:
            return None

        val = self.get_prop_value(prop=self._prop_mode)
        return self._hvac_mode_map.get(val) if val is not None else None

    @property
    def hvac_action(self) -> Optional[HVACAction]:
        """The current hvac action."""
        if self.hvac_mode is None:
            return None
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if self.hvac_mode == HVACMode.FAN_ONLY:
            return HVACAction.FAN
        if self.hvac_mode == HVACMode.COOL:
            return HVACAction.COOLING
        if self.hvac_mode == HVACMode.HEAT:
            return HVACAction.HEATING
        if self.hvac_mode == HVACMode.DRY:
            return HVACAction.DRYING
        return HVACAction.IDLE

    def __ac_state_changed(self, prop: MIoTSpecProperty, value: Any) -> None:
        del prop
        if not isinstance(value, str):
            _LOGGER.error('ac_status value format error, %s', value)
            return

        v_ac_state = {}
        v_split = value.split('_')
        for item in v_split:
            if len(item) < 2:
                continue
            try:
                v_ac_state[item[0]] = int(item[1:])
            except ValueError:
                _LOGGER.error('ac_status value error, %s', item)

        # P: status. 0: on, 1: off
        if 'P' in v_ac_state and self._prop_on:
            self.set_prop_value(prop=self._prop_on, value=v_ac_state['P'] == 0)

        # M: model. 0: cool, 1: heat, 2: auto, 3: fan, 4: dry
        if 'M' in v_ac_state and self._prop_mode:
            mode: Optional[HVACMode] = {
                0: HVACMode.COOL,
                1: HVACMode.HEAT,
                2: HVACMode.AUTO,
                3: HVACMode.FAN_ONLY,
                4: HVACMode.DRY,
            }.get(v_ac_state['M'], None)

            if mode:
                # Optimized: Fast lookup
                val = self._hvac_mode_reverse_map.get(mode)
                if val is not None:
                    self.set_prop_value(prop=self._prop_mode, value=val)

        # T: target temperature
        if 'T' in v_ac_state and self._prop_target_temp:
            self.set_prop_value(prop=self._prop_target_temp,
                                value=v_ac_state['T'])

        # S: fan level. 0: auto, 1: low, 2: media, 3: high
        if 'S' in v_ac_state and self._prop_fan_level:
            self.set_prop_value(prop=self._prop_fan_level,
                                value=v_ac_state['S'])

        # D: swing mode. 0: on, 1: off
        if ('D' in v_ac_state and self._attr_swing_modes and
                len(self._attr_swing_modes) == 2):
            if (SWING_HORIZONTAL in self._attr_swing_modes and
                    self._prop_horizontal_swing):
                self.set_prop_value(prop=self._prop_horizontal_swing,
                                    value=v_ac_state['D'] == 0)
            elif (SWING_VERTICAL in self._attr_swing_modes and
                  self._prop_vertical_swing):
                self.set_prop_value(prop=self._prop_vertical_swing,
                                    value=v_ac_state['D'] == 0)

        self._value_ac_state.update(v_ac_state)
        _LOGGER.debug('ac_state update, %s', self._value_ac_state)


class PtcBathHeater(FeatureTargetTemperature, FeatureTemperature,
                    FeatureFanMode, FeatureSwingMode, FeaturePresetMode):
    """Ptc bath heater"""
    _prop_mode: Optional[MIoTSpecProperty]
    _hvac_mode_map: Optional[dict[int, HVACMode]]
    _hvac_mode_reverse_map: dict[HVACMode, int]

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the ptc bath heater."""
        self._prop_mode = None
        self._hvac_mode_map = None
        self._hvac_mode_reverse_map = {}

        super().__init__(miot_device=miot_device, entity_data=entity_data)
        self._attr_icon = 'mdi:hvac'
        # hvac modes; ClimateEntity has no default, so it is always set
        self._attr_hvac_modes = [HVACMode.AUTO]
        if prop := entity_data.get_prop('mode', 'ptc-bath-heater'):
            if not prop.value_list:
                _LOGGER.error('invalid mode value_list, %s', self.entity_id)
            else:
                self._hvac_mode_map = {}
                for item in prop.value_list.items:
                    if item.name in {'off', 'idle'}:
                        self._hvac_mode_map[item.value] = HVACMode.OFF
                        break

                if self._hvac_mode_map:
                    self._hvac_mode_reverse_map = {
                        v: k for k, v in self._hvac_mode_map.items()
                    }
                    self._attr_hvac_modes = [HVACMode.AUTO, HVACMode.OFF]
                else:
                    # Seen with a spec cached by an older version, whose
                    # mode list lost the off item (XiaoMi/ha_xiaomi_home
                    # issue 1894); converting the spec again restores it
                    _LOGGER.warning(
                        '%s has no off or idle mode, so it cannot be turned '
                        'off from Home Assistant. If the device has an off '
                        'mode, select Update entity conversion rules in the '
                        'integration options', self.entity_id)
        # preset modes
        self._init_preset_modes('ptc-bath-heater', 'mode')

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the target hvac mode."""
        if self._prop_mode is None or hvac_mode != HVACMode.OFF:
            return

        mode_value = self._hvac_mode_reverse_map.get(hvac_mode)
        if mode_value is None or not await self.set_property_async(
                prop=self._prop_mode, value=mode_value):
            raise HomeAssistantError(
                f'set ptc-bath-heater {hvac_mode} failed, {self.entity_id}')

    @property
    def hvac_mode(self) -> Optional[HVACMode]:
        """The current hvac mode."""
        if not self._prop_mode:
            return None
        current_mode = self.get_prop_value(prop=self._prop_mode)
        if current_mode is None:
            return None
        if (self._hvac_mode_map
                and self._hvac_mode_map.get(current_mode) == HVACMode.OFF):
            return HVACMode.OFF
        return HVACMode.AUTO


class Thermostat(FeatureOnOff, FeatureTargetTemperature, FeatureTemperature,
                 FeatureHumidity, FeatureFanMode, FeaturePresetMode):
    """Thermostat"""

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the thermostat."""
        super().__init__(miot_device=miot_device, entity_data=entity_data)

        self._attr_icon = 'mdi:thermostat'
        # hvac modes
        self._attr_hvac_modes = [HVACMode.AUTO, HVACMode.OFF]
        # on/off
        self._init_on_off('thermostat', 'on')
        # preset modes
        self._init_preset_modes('thermostat', 'mode')

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the target hvac mode."""
        await self.set_property_async(
            prop=self._prop_on,
            value=False if hvac_mode == HVACMode.OFF else True)

    @property
    def hvac_mode(self) -> Optional[HVACMode]:
        """The current hvac mode."""
        is_on = self.get_prop_value(prop=self._prop_on)
        if is_on is None:
            return None
        return HVACMode.AUTO if is_on else HVACMode.OFF


class ElectricBlanket(FeatureOnOff, FeatureTargetTemperature,
                      FeatureTemperature, FeaturePresetMode):
    """Electric blanket"""

    def __init__(self, miot_device: MIoTDevice,
                 entity_data: MIoTEntityData) -> None:
        """Initialize the electric blanket."""
        super().__init__(miot_device=miot_device, entity_data=entity_data)

        self._attr_icon = 'mdi:rug'
        # hvac modes
        self._attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
        # on/off
        self._init_on_off('electric-blanket', 'on')
        # preset modes
        self._init_preset_modes('electric-blanket', 'mode')

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the target hvac mode."""
        await self.set_property_async(
            prop=self._prop_on,
            value=False if hvac_mode == HVACMode.OFF else True)

    @property
    def hvac_mode(self) -> Optional[HVACMode]:
        """The current hvac mode."""
        is_on = self.get_prop_value(prop=self._prop_on)
        if is_on is None:
            return None
        return HVACMode.HEAT if is_on else HVACMode.OFF

    @property
    def hvac_action(self) -> Optional[HVACAction]:
        """The current hvac action."""
        if self.hvac_mode is None:
            return None
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        return HVACAction.HEATING
