"""The arguments that Home Assistant passes to the actions of entities.

The entities look them up through the enums of Home Assistant, such as
LightServiceArgument. Here they are written out, as in a call.
"""
# pylint: disable=protected-access
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.xiaomi_home.cover import Cover
from custom_components.xiaomi_home.light import Light
from custom_components.xiaomi_home.water_heater import WaterHeater


def _entity(entity_cls, **attributes):
    """An entity without a device, which records what it would send."""
    entity = entity_cls.__new__(entity_cls)
    for name, value in attributes.items():
        setattr(entity, name, value)
    entity.get_prop_value = MagicMock(return_value=None)
    entity.set_property_async = AsyncMock(return_value=True)
    entity.async_write_ha_state = MagicMock()
    return entity


def _sent(entity) -> list[tuple]:
    return [(call.kwargs["prop"], call.kwargs["value"])
            for call in entity.set_property_async.call_args_list]


@pytest.mark.asyncio
async def test_light_takes_color_temperature_and_color() -> None:
    light = _entity(
        Light, _prop_on=None, _brightness_scale=None, _effect_map=None,
        _prop_color_temp="color-temperature", _prop_color="color")

    await light.async_turn_on(color_temp_kelvin=3000)
    await light.async_turn_on(rgb_color=(1, 2, 3))

    assert _sent(light) == [("color-temperature", 3000), ("color", 0x010203)]


@pytest.mark.asyncio
async def test_cover_takes_a_position() -> None:
    cover = _entity(
        Cover, _prop_current_position=None,
        _prop_target_position="target-position",
        _prop_position_value_range=50, _prop_position_value_min=0)

    await cover.async_set_cover_position(position=40)

    assert _sent(cover) == [("target-position", 20)]


@pytest.mark.asyncio
async def test_water_heater_takes_a_temperature() -> None:
    heater = _entity(WaterHeater, _prop_target_temp="target-temperature")

    await heater.async_set_temperature(temperature=45)

    assert _sent(heater) == [("target-temperature", 45)]
