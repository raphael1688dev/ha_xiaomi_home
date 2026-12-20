"""Vacuum status words map to the right activity."""
from unittest.mock import MagicMock

import pytest
from homeassistant.components.vacuum import VacuumActivity

from custom_components.xiaomi_home.miot.miot_device import MIoTDevice
from custom_components.xiaomi_home.miot.miot_spec import MIoTSpecInstance
from custom_components.xiaomi_home.vacuum import Vacuum

# Status values of xiaomi.vacuum.ov21cn (Xiaomi Robot Vacuum 5 Pro).
_STATUS = [
    (1, 'Idle'), (2, 'Charging'), (3, 'BreakCharging'), (4, 'Sweeping'),
    (5, 'Paused'), (6, 'Go Charging'), (9, 'Charged'), (15, 'Error'),
    (19, 'GoChargeBreak'),
]


def _action(iid: int, name: str, desc: str) -> dict:
    return {
        'iid': iid,
        'type': f'urn:miot-spec-v2:action:{name}:00002801:test-v1:1',
        'name': name,
        'description': desc,
        'description_trans': desc,
        'in': [],
        'out': [],
    }


def _vacuum() -> Vacuum:
    urn = 'urn:miot-spec-v2:device:vacuum:0000A006:test-v1:1'
    spec = MIoTSpecInstance.load({
        'urn': urn,
        'name': 'vacuum',
        'description': 'Robot Cleaner',
        'description_trans': 'Robot Cleaner',
        'services': [{
            'iid': 2,
            'type': 'urn:miot-spec-v2:service:vacuum:00007810:test-v1:1',
            'name': 'vacuum',
            'description': 'Robot Cleaner',
            'description_trans': 'Robot Cleaner',
            'properties': [{
                'iid': 2,
                'type': 'urn:miot-spec-v2:property:status:00000007:test-v1:1',
                'name': 'status',
                'description': 'Status',
                'description_trans': 'Status',
                'format': 'uint8',
                'access': ['read', 'notify'],
                'unit': None,
                'value_range': None,
                'value_list': [
                    # The parser stores names slugified and in lower case.
                    {'name': desc.lower().replace(' ', '_'), 'value': value,
                     'description': desc}
                    for value, desc in _STATUS],
                'precision': 0,
            }],
            'events': [],
            'actions': [
                _action(1, 'start-sweep', 'Start Sweep'),
                _action(2, 'stop-sweeping', 'Stop Sweeping'),
            ],
        }],
    })
    miot_client = MagicMock()
    miot_client.area_name_rule = 'none'
    device = MIoTDevice(
        miot_client=miot_client,
        device_info={
            'did': '123456', 'name': 'Vacuum',
            'model': 'xiaomi.vacuum.ov21cn'},
        spec_instance=spec)
    device.spec_transform()
    entity_data = device.entity_list['vacuum'][0]
    return Vacuum(miot_device=device, entity_data=entity_data)


@pytest.mark.parametrize(('value', 'activity'), [
    (2, VacuumActivity.DOCKED),
    # Charging in the middle of a job (upstream PR 1906).
    (3, VacuumActivity.DOCKED),
    (4, VacuumActivity.CLEANING),
    (5, VacuumActivity.PAUSED),
    (6, VacuumActivity.RETURNING),
    # Returning to charge in the middle of a job (upstream PR 1906).
    (19, VacuumActivity.RETURNING),
    (15, VacuumActivity.ERROR),
    (1, VacuumActivity.IDLE),
])
def test_status_activity(value: int, activity: VacuumActivity) -> None:
    vacuum = _vacuum()
    vacuum._prop_value_map[vacuum._prop_status] = value  # pylint: disable=protected-access
    assert vacuum.activity == activity
