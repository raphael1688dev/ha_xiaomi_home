"""Parsed specs are parsed again when their conversion rules change.

The parsed spec cache never expired, so a fix in spec_modify.yaml (or the
other rule files) did not reach a device whose spec was already cached until
its user ran "Update conversion rules" (XiaoMi/ha_xiaomi_home#1887).
"""
# pylint: disable=protected-access
import time
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.xiaomi_home.miot.miot_spec import (
    MIoTSpecInstance, MIoTSpecParser)

CO2_URN = 'urn:miot-spec-v2:device:air-monitor:0000A008:miaomiaoce-co2:1'
OTHER_URN = 'urn:miot-spec-v2:device:light:0000A001:yeelink-lamp22:1'


class _Storage:
    """In-memory MIoTStorage."""

    def __init__(self) -> None:
        self.files: dict = {('miot_specs', 'spec_std_lib'): {
            'data': {}, 'ts': int(time.time())}}

    async def load_async(self, domain, name, type_=None):
        del type_
        return self.files.get((domain, name))

    async def save_async(self, domain, name, data):
        self.files[(domain, name)] = data
        return True


def _instance(urn: str) -> dict:
    return {'type': urn, 'description': 'device', 'services': []}


async def _parser(download=None):
    storage = _Storage()
    parser = MIoTSpecParser(lang='en', storage=storage)
    with patch.object(parser._std_lib, 'load'):
        await parser.init_async()
    parser._MIoTSpecParser__get_instance = download or AsyncMock(
        side_effect=_instance)
    parser._multi_lang.set_spec_async = AsyncMock()
    return parser, storage


def _cached(storage: _Storage, urn: str) -> dict:
    return storage.files[('miot_specs', f'{urn}_en')]


@pytest.mark.asyncio
async def test_a_parsed_spec_records_its_rules_and_is_reused() -> None:
    parser, storage = await _parser()
    assert isinstance(await parser.parse(CO2_URN), MIoTSpecInstance)
    assert _cached(storage, CO2_URN)['rules'] == parser.rules_fingerprint(
        CO2_URN)

    assert isinstance(await parser.parse(CO2_URN), MIoTSpecInstance)
    parser._MIoTSpecParser__get_instance.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_spec_cached_by_an_older_release_is_parsed_again() -> None:
    """Caches written before this change have no fingerprint."""
    parser, storage = await _parser()
    storage.files[('miot_specs', f'{CO2_URN}_en')] = {
        **_instance(CO2_URN), 'urn': CO2_URN, 'name': 'old',
        'description_trans': 'old'}

    instance = await parser.parse(CO2_URN)

    parser._MIoTSpecParser__get_instance.assert_awaited_once()
    assert instance.name == 'air-monitor'
    assert _cached(storage, CO2_URN)['rules'] == parser.rules_fingerprint(
        CO2_URN)


@pytest.mark.asyncio
async def test_an_older_cache_without_rules_is_kept() -> None:
    """Parsing every device again after the upgrade could only pick up newer
    translations, which the entity ID migration turns into renamed
    entities. Only specs that have a rule are parsed again."""
    parser, storage = await _parser()
    assert not parser.has_rules(OTHER_URN)
    storage.files[('miot_specs', f'{OTHER_URN}_en')] = {
        **_instance(OTHER_URN), 'urn': OTHER_URN, 'name': 'cached',
        'description_trans': 'cached'}

    assert (await parser.parse(OTHER_URN)).name == 'cached'
    parser._MIoTSpecParser__get_instance.assert_not_awaited()
    # Recorded now, so a rule added for it later is noticed
    assert _cached(storage, OTHER_URN)['rules'] == parser.rules_fingerprint(
        OTHER_URN)


@pytest.mark.asyncio
async def test_offline_keeps_the_cached_spec_and_tries_only_once() -> None:
    """A failed download must not lose the device, nor wait for every
    outdated spec in turn."""
    parser, storage = await _parser(download=AsyncMock(return_value=None))
    for urn in (CO2_URN, OTHER_URN):
        storage.files[('miot_specs', f'{urn}_en')] = {
            **_instance(urn), 'urn': urn, 'name': 'cached',
            'description_trans': 'cached', 'rules': 'older'}

    for urn in (CO2_URN, OTHER_URN):
        instance = await parser.parse(urn)
        assert instance.name == 'cached'
    parser._MIoTSpecParser__get_instance.assert_awaited_once()


@pytest.mark.asyncio
async def test_only_the_rules_of_the_urn_count() -> None:
    parser, _ = await _parser()
    co2, other = (parser.rules_fingerprint(CO2_URN),
                  parser.rules_fingerprint(OTHER_URN))
    # The shipped fix for this sensor is part of its fingerprint
    assert parser._spec_modify.rules_for(CO2_URN) == {
        'prop.3.1029': {'value-range': [400, 5000, 1]}}

    parser._spec_modify._data[OTHER_URN] = {'prop.2.1': {'unit': 'ppm'}}
    assert parser.rules_fingerprint(CO2_URN) == co2
    assert parser.rules_fingerprint(OTHER_URN) != other

    parser._spec_filter._data[':'.join(CO2_URN.split(':')[:6])] = {
        'properties': ['3.1029']}
    assert parser.rules_fingerprint(CO2_URN) != co2


@pytest.mark.asyncio
async def test_an_alias_follows_the_rules_it_points_to() -> None:
    parser, _ = await _parser()
    target = 'urn:miot-spec-v2:device:test:0000A000:target:1'
    alias = 'urn:miot-spec-v2:device:test:0000A000:alias:1'
    parser._spec_modify._data[target] = {'prop.2.1': {'unit': 'ppm'}}
    parser._spec_modify._data[alias] = target
    before = parser.rules_fingerprint(alias)

    parser._spec_modify._data[target] = {'prop.2.1': {'unit': 'ppb'}}
    assert parser.rules_fingerprint(alias) != before
