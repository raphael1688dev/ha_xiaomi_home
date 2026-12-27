"""Xiaomi speakers whose spec only notifies the playing state."""
# pylint: disable=protected-access
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.xiaomi_home.miot.miot_device import MIoTDevice

from .test_spec_cache import _parser


def _type(kind: str, name: str, code: str) -> str:
    return f'urn:miot-spec-v2:{kind}:{name}:{code}:xiaomi-test:1'


def _speaker(urn: str) -> dict:
    """The services of the released specs the media player is built from."""
    return {'type': urn, 'description': 'Speaker', 'services': [{
        'iid': 2, 'type': _type('service', 'speaker', '0000781C'),
        'description': 'Speaker',
        'properties': [{
            'iid': 1, 'type': _type('property', 'volume', '00000013'),
            'description': 'Volume', 'format': 'uint8',
            'access': ['read', 'write'], 'value-range': [1, 100, 1],
        }, {
            'iid': 2, 'type': _type('property', 'mute', '00000040'),
            'description': 'Mute', 'format': 'bool',
            'access': ['read', 'write']}],
    }, {
        'iid': 3, 'type': _type('service', 'play-control', '0000781D'),
        'description': 'Play Control',
        'properties': [{
            'iid': 1, 'type': _type('property', 'playing-state', '0000002F'),
            'description': 'Playing State', 'format': 'uint8',
            'access': ['notify'], 'value-list': [
                {'value': 1, 'description': 'Playing'},
                {'value': 2, 'description': 'Pause'}]}],
        'actions': [
            {'iid': iid, 'type': _type('action', name, f'0000280{iid}'),
             'description': name, 'in': [], 'out': []}
            for iid, name in enumerate(
                ('play', 'pause', 'next', 'previous'), start=1)],
    }]}


@pytest.mark.asyncio
@pytest.mark.parametrize('model', ['l04m', 'l06a', 'lx04', 'lx06'])
async def test_speaker_becomes_a_media_player(model: str) -> None:
    """Without the read access the speaker got no media player."""
    urn = f'urn:miot-spec-v2:device:speaker:0000A015:xiaomi-{model}:2'
    parser, _ = await _parser(AsyncMock(side_effect=_speaker))
    miot_client = MagicMock()
    miot_client.area_name_rule = 'none'
    device = MIoTDevice(
        miot_client=miot_client,
        device_info={'did': '123456', 'name': 'Speaker',
                     'model': f'xiaomi.wifispeaker.{model}'},
        spec_instance=await parser.parse(urn))
    device.spec_transform()

    assert len(device.entity_list['wifi-speaker']) == 1
