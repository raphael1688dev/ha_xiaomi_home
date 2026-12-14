"""Entities pick up a device state change made before they were added.

Each entity copies the device's online state when it is built, but hears of
changes only after it subscribes in async_added_to_hass. A device that went
online or offline in between stayed shown in its old state until the next
change (from upstream XiaoMi/ha_xiaomi_home pull request 1896).
"""
# pylint: disable=protected-access
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.xiaomi_home.climate import FeatureFanMode
from custom_components.xiaomi_home.miot.miot_device import (
    MIoTActionEntity, MIoTEventEntity)

from .test_climate_light import _prop
from .test_entity_poll import _switch
from .test_ha_compliance import _mock_miot_device, _mock_service_entity_data


def _service_entity(miot_device):
    prop = _prop("fan-level", "fan-control", "uint8", [1, 4, 1])
    entity_data = _mock_service_entity_data("fan-control", [prop])
    entity_data.get_prop = lambda name, service=None: None
    entity_data.events = []
    return FeatureFanMode(miot_device=miot_device, entity_data=entity_data)


class _Event(MIoTEventEntity):
    def on_event_occurred(self, name, arguments=None) -> None:
        """Not used here."""


def _bare(cls, miot_device):
    """An event or action entity with what async_added_to_hass reads."""
    entity = cls.__new__(cls)
    entity.miot_device = miot_device
    entity.service = SimpleNamespace(iid=2)
    entity.spec = SimpleNamespace(iid=1)
    entity._attr_available = miot_device.online
    return entity


@pytest.mark.asyncio
@pytest.mark.parametrize("build", [
    _service_entity,
    _switch,
    lambda device: _bare(_Event, device),
    lambda device: _bare(MIoTActionEntity, device),
], ids=["service", "property", "event", "action"])
@pytest.mark.parametrize("online_at_add", [True, False])
async def test_state_change_before_add_is_kept(build, online_at_add) -> None:
    miot_device = _mock_miot_device()
    miot_device.online = not online_at_add
    entity = build(miot_device)
    assert entity.available is (not online_at_add)

    miot_device.online = online_at_add  # no subscriber was there to hear it
    await entity.async_added_to_hass()

    assert entity.available is online_at_add


@pytest.mark.asyncio
async def test_service_entity_reads_values_when_online_at_add() -> None:
    """A device that came online before the entity was added is read."""
    miot_device = _mock_miot_device()
    miot_device.online = False
    entity = _service_entity(miot_device)
    entity._MIoTServiceEntity__refresh_props_value = MagicMock()

    miot_device.online = True
    await entity.async_added_to_hass()

    entity._MIoTServiceEntity__refresh_props_value.assert_called_once_with()
