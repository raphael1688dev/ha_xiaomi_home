"""Native MIIO control, also behind the central hub gateway.

- The translator (miot_lan.py): the write command (setter name and the
  lambda's params), rejections of what the table does not cover, and the
  code of a miIO error reply.
- A table that fails to import disables MIIO, not the integration.
- The table's lambdas: reading a property with the device values of its
  read deps, writing with fresh write deps and the range maximum, failing
  lambdas; which maximum entities hand the lambdas.
- The LAN layer runs alongside a visible gateway while a client has MIIO
  devices, and then serves only them.
- Where the native path serves a property (the table covers it and the
  device is online over the LAN), writes take it and the gateway yields;
  without the LAN it takes over. With local polling (Local mode, or Auto
  with local_first) the gateway and the cloud yield its reads too; with
  cloud_first and in Cloud mode polls follow the priority, except that
  the gateway leaves to the LAN what the cloud did not return.
- The poll cycle: the gateway's success does not take the turn from the
  LAN it yielded properties to; with a gateway, the LAN reader takes
  only MIIO devices.

Real MIoTLan, MIoTClient and diagnostics code; only what they talk to is
a double: the LAN thread, sockets, transports and devices. The models and
their MIIO table are made up, so the tests do not depend on real devices.
"""
# pylint: disable=protected-access
import asyncio
import importlib.abc
import importlib.util
import logging
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.xiaomi_home import diagnostics
from custom_components.xiaomi_home.miot import miot_lan as miot_lan_module
from custom_components.xiaomi_home.miot.miot_client import (
    CtrlMode, MIoTClient, REFRESH_PROPS_DELAY)
from custom_components.xiaomi_home.miot.miot_cloud_manager import (
    MIoTCloudManager)
from custom_components.xiaomi_home.miot.miot_device import (
    MIoTPropertyEntity, MIoTServiceEntity)
from custom_components.xiaomi_home.miot.miot_error import (
    MIoTClientError, MIoTError, MIoTErrorCode)
from custom_components.xiaomi_home.miot.miot_lan import MIoTLan
from custom_components.xiaomi_home.miot.miot_lan_manager import MIoTLanManager

from .test_climate_light import _prop
from .test_diagnostics import _client as _diagnostics_client
from .test_ha_compliance import _mock_miot_device, _mock_service_entity_data

TOKEN = 'a' * 32
SYNTH = 'test.synthetic.m1'
PLAIN = 'test.synthetic.plain'
SYNTH_SPEC = {
    'miio_specs': {
        'prop.2.1': {
            'prop': 'level', 'setter': True, 'read_deps': ['boost'],
            'write_deps': ['boost'],
            'template': lambda value, props, max_val: (
                value // 10 + (100 if props.get('boost') else 0)),
            'set_template': lambda value, props, max_val: {
                'method': 'set_boost' if props.get('boost') else 'set_level',
                'params': [value * (1 if max_val == 100 else 10)]}},
        'prop.2.2': {'prop': 'raw', 'setter': True},
        'prop.2.3': {
            'prop': 'broken', 'setter': True,
            'template': lambda value, props, max_val: int('x'),
            'set_template': lambda value, props, max_val: int('x')},
        'prop.2.4': {
            'prop': 'power', 'setter': 'set_switch',
            'set_template': lambda value, props, max_val: [
                'on' if value else 'off', 'smooth']},
        'prop.2.5': {'prop': 'reading'},
        'prop.2.6': {
            'prop': 'swing', 'setter': True, 'read_deps': ['tilt'],
            'template': lambda value, props, max_val: (
                value == 'on' and props.get('tilt') == 0),
            'set_template': lambda value, props, max_val: [
                'on' if value else 'off']},
        'prop.2.7': {
            'prop': 'angle', 'setter': True, 'write_deps': ['swing'],
            'template': lambda value, props, max_val: value > 0,
            'set_template': lambda value, props, max_val: [
                value, 'on' if props.get('swing') == 'on' else 'off']},
    }}


@pytest.fixture(autouse=True)
def synthetic_table():
    """During each test the MIIO table holds only the synthetic model."""
    with patch.dict(miot_lan_module.MIIO_SPECS, {SYNTH: SYNTH_SPEC},
                    clear=True):
        yield


# --- the translator --------------------------------------------------------

async def _synth(siid, piid, state, write=None, max_val=None, reply=None):
    """A synthetic device: get_prop returns values from state (None, or a
    name not in state: the device does not answer), write commands are
    collected in sent and answered with reply."""
    sent = []

    async def fake(did, msg, timeout_ms=10000):  # pylint: disable=unused-argument
        sent.append(msg)
        if msg['method'] != 'get_prop':
            return reply or {'result': ['ok']}
        if state is None or not set(msg['params']) <= set(state):
            return {'code': MIoTErrorCode.CODE_TIMEOUT.value}
        return {'result': [state[name] for name in msg['params']]}
    lan = object.__new__(MIoTLan)
    lan._init_done = True
    lan._lan_devices = {'1': SimpleNamespace(did='1', model=SYNTH)}
    with patch.object(MIoTLan, '_MIoTLan__call_api_async',
                      AsyncMock(side_effect=fake)):
        if write is None:
            result = await lan.get_prop_async(did='1', siid=siid, piid=piid)
        else:
            result = await lan.set_prop_async(
                did='1', siid=siid, piid=piid, value=write, max_val=max_val)
    return result, sent


def test_error_code_members_exist() -> None:
    """The translator's rejections name these members (they were missing
    and raised AttributeError)."""
    assert MIoTErrorCode.CODE_INVALID_PROPERTY.value == -10061
    assert MIoTErrorCode.CODE_PROPERTY_NOT_WRITABLE.value == -10062


@pytest.mark.asyncio
async def test_the_write_command_and_rejections() -> None:
    _, sent = await _synth(2, 4, {}, write=False)
    assert sent == [{'method': 'set_switch', 'params': ['off', 'smooth']}]
    # outside the table there is no miio command to read with
    assert await _synth(99, 99, {}) == (None, [])
    with pytest.raises(MIoTError) as err:
        await _synth(99, 99, {}, write=1)
    assert err.value.code is MIoTErrorCode.CODE_INVALID_PROPERTY
    with pytest.raises(MIoTError) as err:
        await _synth(2, 5, {}, write=5)                 # no setter
    assert err.value.code is MIoTErrorCode.CODE_PROPERTY_NOT_WRITABLE


@pytest.mark.asyncio
async def test_native_error_code() -> None:
    result, _ = await _synth(2, 2, {}, write=True, reply={
        'error': {'code': -6011, 'message': 'device_poweroff'}})
    assert result == {'code': -6011, 'message': 'device_poweroff'}
    # a transport timeout keeps its own code
    result, _ = await _synth(2, 2, {}, write=True, reply={
        'code': MIoTErrorCode.CODE_TIMEOUT.value, 'error': 'timeout'})
    assert result['code'] == MIoTErrorCode.CODE_TIMEOUT.value


def test_a_broken_table_does_not_break_the_import(caplog) -> None:
    """A table with a syntax error does not break the integration's
    import: MIIO control is disabled, with one error in the log."""
    table = 'custom_components.xiaomi_home.miot.miio_specs'

    class _BrokenTable(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path, target=None):
            del path, target
            if fullname == table:
                raise SyntaxError('broken table')
            return None

    spec = importlib.util.spec_from_file_location(
        'custom_components.xiaomi_home.miot._miot_lan_copy',
        miot_lan_module.__file__)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules), patch.object(
            sys, 'meta_path', [_BrokenTable(), *sys.meta_path]):
        sys.modules.pop(table, None)
        with caplog.at_level(logging.ERROR):
            spec.loader.exec_module(module)
    assert module.MIIO_SPECS == {}
    assert 'import miio_specs failed' in caplog.text
    assert 'broken table' in caplog.text          # the log names the cause


@pytest.mark.asyncio
async def test_a_read_lambda_gets_the_device_values_of_its_deps() -> None:
    value, sent = await _synth(2, 1, {'level': 35, 'boost': 1})
    assert value == 103
    assert sent == [{'method': 'get_prop', 'params': ['level']},
                    {'method': 'get_prop', 'params': ['boost']}]
    assert (await _synth(2, 1, {'level': 35}))[0] == 3     # dep unanswered
    assert (await _synth(2, 2, {'raw': 'x'}))[0] == 'x'     # no lambda
    assert (await _synth(2, 1, None))[0] is None            # no answer


@pytest.mark.asyncio
async def test_only_the_deps_of_the_running_lambda_are_read() -> None:
    """A read reads read_deps, a write write_deps, and nothing when the
    lambda needs nothing: a value read for the other lambda is a request
    for nothing."""
    value, sent = await _synth(2, 6, {'swing': 'on', 'tilt': 0})
    assert value is True
    assert sent == [{'method': 'get_prop', 'params': ['swing']},
                    {'method': 'get_prop', 'params': ['tilt']}]
    _, sent = await _synth(2, 6, {}, write=False)
    assert sent == [{'method': 'set_swing', 'params': ['off']}]
    value, sent = await _synth(2, 7, {'angle': 90})
    assert value is True
    assert sent == [{'method': 'get_prop', 'params': ['angle']}]
    _, sent = await _synth(2, 7, {'swing': 'on'}, write=45)
    assert sent == [{'method': 'get_prop', 'params': ['swing']},
                    {'method': 'set_angle', 'params': [45, 'on']}]


@pytest.mark.asyncio
async def test_a_write_lambda_gets_fresh_deps_and_the_range_max() -> None:
    _, sent = await _synth(2, 1, {'boost': 0}, write=3)
    assert sent[-1] == {'method': 'set_level', 'params': [30]}
    _, sent = await _synth(2, 1, {'boost': 1}, write=3, max_val=100)
    assert sent == [{'method': 'get_prop', 'params': ['boost']},
                    {'method': 'set_boost', 'params': [3]}]
    with pytest.raises(MIoTError) as err:                    # dep unanswered
        await _synth(2, 1, {}, write=3)
    assert err.value.code is MIoTErrorCode.CODE_UNAVAILABLE
    _, sent = await _synth(2, 2, {}, write=7)                 # no lambda
    assert sent == [{'method': 'set_raw', 'params': [7]}]


@pytest.mark.asyncio
async def test_a_failing_lambda() -> None:
    """A failing lambda: a read does not return the untranslated value, a
    write is not sent."""
    assert (await _synth(2, 3, {'broken': 5}))[0] is None
    with pytest.raises(MIoTError) as err:
        await _synth(2, 3, {}, write=1)
    assert err.value.code is MIoTErrorCode.CODE_INVALID_PARAMS


@pytest.mark.asyncio
@pytest.mark.parametrize('ranges,max_val', [
    ({'value_range': [1, 4, 1]}, 4),
    ({'value_list': [{'name': 'low', 'value': 1, 'description': 'Low'},
                     {'name': 'high', 'value': 2, 'description': 'High'}]},
     None),
])
async def test_entities_hand_the_lambdas_the_range_max(ranges, max_val) -> None:
    """A write lambda's max_val is the property's range maximum, None for a
    value list: with 100 the lambda would take levels for percents."""
    prop = _prop('fan-level', 'fan-control', 'uint8', **ranges)
    prop.platform = 'fan'
    prop.service.description_trans = 'Fan'
    device = _mock_miot_device()
    device.miot_client.main_loop = SimpleNamespace(time=lambda: 0.0)
    device.miot_client.set_prop_async = AsyncMock(return_value=True)
    service_entity = MIoTServiceEntity(
        miot_device=device,
        entity_data=_mock_service_entity_data('fan-control', [prop]))
    await service_entity.set_property_async(
        prop=prop, value=1, write_ha_state=False)
    prop_entity = MIoTPropertyEntity(miot_device=device, spec=prop)
    prop_entity.async_write_ha_state = MagicMock()
    await prop_entity.set_property_async(1)
    assert [call.kwargs['max_val'] for call in
            device.miot_client.set_prop_async.await_args_list] == [
                max_val, max_val]


# --- the write path and the control path -----------------------------------

def _client(*, mode=CtrlMode.AUTO, model=SYNTH, lan_online=True, gw=True):
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._ctrl_mode = mode
    client._entry_data = {}
    client._i18n = SimpleNamespace(translate_str=lambda key: key)
    client._device_list_cache = {'1': {'model': model}}
    client._device_list_lan = {'1': {'online': lan_online}}
    client._device_list_cloud = {'1': {'online': True}}
    client._device_list_gateway = ({'1': {
        'online': True, 'specv2_access': True, 'group_id': 'g'}}
        if gw else {})
    client.calls = []

    def route(kind, value):
        async def _call(*_a, **_k):
            client.calls.append(kind)
            return value
        return AsyncMock(side_effect=_call)
    client._mips_local = {'g': SimpleNamespace(
        set_prop_async=route('gw', {'code': 0}),
        action_async=route('gw.action', {'code': 0, 'out': []}))} if gw else {}
    client._miot_lan = SimpleNamespace(
        set_prop_async=route('lan', {'code': 0}),
        action_async=route('lan.action', {'code': 0, 'out': []}))
    client._http = SimpleNamespace(
        set_prop_async=route('cloud', [{'code': 0}]),
        action_async=route('cloud.action', {'code': 0, 'out': []}))
    return client


@pytest.mark.asyncio
@pytest.mark.parametrize('kwargs,siid,piid,expected', [
    ({}, 2, 2, ['lan']),                                # native first
    ({'lan_online': False}, 2, 2, ['gw']),              # LAN gone: gateway
    ({'lan_online': False, 'gw': False}, 2, 2, ['cloud']),
    ({}, 2, 5, ['gw']),                                 # no setter: gateway
    ({'gw': False}, 99, 99, ['cloud']),                 # no MIIO command
    ({'model': PLAIN}, 2, 2, ['gw']),                   # plain device: as base
    ({'model': PLAIN, 'gw': False}, 2, 2, ['lan']),
], ids=['native', 'lan-gone', 'lan-gone-no-gw', 'no-setter', 'uncovered',
        'plain-gw', 'plain-lan'])
async def test_write_route(kwargs, siid, piid, expected) -> None:
    client = _client(**kwargs)
    assert await client.set_prop_async('1', siid, piid, 1) is True
    assert client.calls == expected


@pytest.mark.asyncio
async def test_write_local_mode_without_any_path_fails() -> None:
    client = _client(mode=CtrlMode.LOCAL, lan_online=False, gw=False)
    with pytest.raises(MIoTClientError):
        await client.set_prop_async('1', 2, 2, 100)
    assert not client.calls


@pytest.mark.asyncio
async def test_translator_errors_reach_home_assistant_as_client_errors(
) -> None:
    client = _client(gw=False)
    client._miot_lan = SimpleNamespace(set_prop_async=AsyncMock(
        side_effect=MIoTError('Invalid result',
                              MIoTErrorCode.CODE_INTERNAL_ERROR)))
    with pytest.raises(MIoTClientError, match='Invalid result'):
        await client.set_prop_async('1', 2, 2, 100)



@pytest.mark.asyncio
async def test_action_never_uses_the_lan_for_miio() -> None:
    """There is no MIIO action translator: a LAN attempt would only wait
    out its timeout."""
    client = _client()
    assert await client.action_async('1', 2, 1, []) == []
    assert client.calls == ['gw.action']
    client = _client(gw=False)
    assert await client.action_async('1', 2, 1, []) == []
    assert client.calls == ['cloud.action']


def test_control_path() -> None:
    assert _client().get_device_control_path('1') == 'miIO'
    assert _client(lan_online=False).get_device_control_path('1') == 'Gateway'
    assert _client(model=PLAIN).get_device_control_path('1') == 'Gateway'
    assert _client(model=PLAIN, gw=False).get_device_control_path('1') == 'LAN'


def test_diagnostics_list_the_miio_models() -> None:
    other = 'test.synthetic.m0'
    client = _diagnostics_client()
    client.device_list = {'1': {'model': SYNTH}, '2': {'model': PLAIN},
                          '3': {'model': SYNTH}, '4': {'model': other}}
    with patch.dict(miot_lan_module.MIIO_SPECS, {other: SYNTH_SPEC}):
        assert diagnostics._client_summary(client)['miio_models'] == [
            other, SYNTH]


@pytest.mark.asyncio
@pytest.mark.parametrize('reply,text', [
    ({'code': -6011, 'message': 'device_poweroff'},
     'Execution error, device_poweroff, code=-6011'),
    ({'code': -6011}, 'Execution error, Unknown error, code=-6011'),
    ({'code': -10002, 'message': 'invalid_arg'},
     'Execution error, Invalid parameter'),
], ids=['device-text', 'no-text', 'common-text'])
async def test_a_lan_write_error_shows_the_devices_own_text(
        reply, text) -> None:
    """miIO codes have no texts of their own: the text the device sent is
    shown with the code; a code with a common text is shown as before."""
    client = _client(gw=False)
    i18n = {'miot.client.device_exec_error': 'Execution error',
            'error.common.-10000': 'Unknown error',
            'error.common.-10002': 'Invalid parameter'}

    def translate_str(key):
        return i18n.get(key)
    client._i18n = SimpleNamespace(translate_str=translate_str)
    client._miot_lan = SimpleNamespace(
        set_prop_async=AsyncMock(return_value=reply))
    with pytest.raises(MIoTClientError) as err:
        await client.set_prop_async('1', 2, 2, 1)
    assert str(err.value) == text


@pytest.mark.asyncio
async def test_miio_devices_get_their_ip_in_every_region() -> None:
    """CN passes no IP for other devices (upstream); MIIO devices are
    probed by unicast everywhere."""
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._uid = 'uid'
    client._cloud_server = 'cn'
    client._device_list_lan = {}
    client._device_list_cache = {
        '1': {'token': TOKEN, 'model': SYNTH, 'connect_type': 0,
              'local_ip': '192.168.1.10'},
        '2': {'token': TOKEN, 'model': PLAIN, 'connect_type': 0,
              'local_ip': '192.168.1.11'}}
    offered = {}

    def update_devices(devices):
        offered.update(devices)
    client._miot_lan = SimpleNamespace(
        sub_device_state=lambda **kwargs: None,
        get_dev_list_async=AsyncMock(return_value={}),
        update_devices=update_devices)
    await client._MIoTClient__on_miot_lan_state_change(True)
    assert offered['1']['ip'] == '192.168.1.10'
    assert offered['2']['ip'] is None


@pytest.mark.asyncio
async def test_a_refreshed_device_list_is_reported_before_the_offer() -> None:
    """A MIIO device that comes with a cloud refresh is reported first: the
    report can start a LAN layer that was down behind the hub, which then
    gets the offer, with the device's IP in CN."""
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._uid = 'uid'
    client._cloud_server = 'cn'
    client._ctrl_mode = CtrlMode.AUTO
    client._entry_data = {}
    client._refresh_cloud_devices_timer = None
    client._display_devs_notify = False
    client._persistence_notify = lambda *args: None
    client._device_list_cache = {}
    cloud_list = {
        '1': {'token': TOKEN, 'model': SYNTH, 'connect_type': 0,
              'local_ip': '192.168.1.10'},
        '2': {'token': TOKEN, 'model': PLAIN, 'connect_type': 0,
              'local_ip': '192.168.1.11'}}
    client._http = SimpleNamespace(
        get_devices_async=AsyncMock(return_value={'devices': cloud_list}))
    offered = {}

    async def set_miio_required_async(key, required):
        assert key == 'uid-cn'
        lan.init_done = required          # behind the hub: the report starts it

    def update_devices(devices):
        offered.update(devices)
    lan = SimpleNamespace(init_done=False, update_devices=update_devices,
                          set_miio_required_async=set_miio_required_async)
    client._miot_lan = lan

    async def update_from_cloud(cloud_list):
        client._device_list_cache.update(cloud_list)
    with patch.object(MIoTClient,
                      '_MIoTClient__update_devices_from_cloud_async',
                      side_effect=update_from_cloud):
        await client._MIoTClient__refresh_cloud_devices_async()
    assert offered['1']['ip'] == '192.168.1.10'
    assert offered['2']['ip'] is None


# --- the poll readers ------------------------------------------------------

def _poll(lan_online, keys, mode=CtrlMode.AUTO, priority='cloud_first'):
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._ctrl_mode = mode
    client._entry_data = {'poll_priority': priority}
    client._device_list_cache = {'1': {'model': SYNTH}}
    client._device_list_lan = {'1': {'online': lan_online}}
    client._device_list_gateway = {'1': {'online': True, 'group_id': 'g'}}
    client._refresh_props_list = {
        f'1|{s}|{p}': {'did': '1', 'siid': s, 'piid': p} for s, p in keys}
    client._refresh_props_attempts = {}
    client._refresh_props_cloud_missed = set()
    client._refresh_props_attempted = False
    calls = []

    def reader(kind, value):
        async def _get(did, siid, piid, timeout_ms):  # pylint: disable=unused-argument
            calls.append((kind, siid, piid))
            return value
        return AsyncMock(side_effect=_get)
    client._mips_local = {'g': SimpleNamespace(get_prop_async=reader('gw', 7))}
    client._miot_lan = SimpleNamespace(init_done=True,
                                       get_prop_async=reader('lan', 100))
    client.on_prop_msg = lambda params, ctx: None
    client._lan_manager = MIoTLanManager(client)
    return client, calls


@pytest.mark.asyncio
@pytest.mark.parametrize('mode,priority,lan_online,gw_reads', [
    (CtrlMode.AUTO, 'cloud_first', True, True),
    (CtrlMode.AUTO, 'local_first', True, False),
    (CtrlMode.LOCAL, 'cloud_first', True, False),
    (CtrlMode.AUTO, 'local_first', False, True),
    (CtrlMode.LOCAL, 'cloud_first', False, True),
], ids=['cloud-first', 'local-first', 'local', 'local-first-no-lan',
        'local-no-lan'])
async def test_the_gateway_yields_to_the_lan_only_in_local_polling(
        mode, priority, lan_online, gw_reads) -> None:
    client, calls = _poll(lan_online, [(2, 2)], mode, priority)
    assert await client._lan_manager.refresh_props_from_gw() is gw_reads
    if gw_reads:
        assert calls == [('gw', 2, 2)]
    else:
        assert await client._lan_manager.refresh_props_from_lan()
        assert calls == [('lan', 2, 2)]


@pytest.mark.asyncio
async def test_lan_reader_skips_properties_without_a_miio_command() -> None:
    client, calls = _poll(True, [(99, 99)])
    assert not await client._lan_manager.refresh_props_from_lan()
    assert not calls and '1|99|99' in client._refresh_props_list


def _cycle(mode, lan_online, priority='cloud_first'):
    """A whole refresh cycle with the real managers: a MIIO device 'm'
    and a plain device 'n'."""
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._ctrl_mode = mode
    client._entry_data = {'poll_priority': priority}
    client._device_list_cache = {'m': {'model': SYNTH}, 'n': {'model': PLAIN}}
    client._device_list_lan = {'m': {'online': True}} if lan_online else {}
    client._device_list_cloud = {'m': {'online': True}, 'n': {'online': True}}
    client._device_list_gateway = {}
    client._mips_local = {}
    client._network = SimpleNamespace(network_status=True)
    client._refresh_props_list = {
        'm|2|2': {'did': 'm', 'siid': 2, 'piid': 2},
        'n|2|1': {'did': 'n', 'siid': 2, 'piid': 1}}
    client._refresh_props_attempts = {}
    client._refresh_props_cloud_missed = set()
    client._refresh_props_retry_count = 0
    client._refresh_props_attempted = False
    client._refresh_props_timer = None
    client._main_loop = SimpleNamespace(call_later=lambda *a, **k: None)
    cloud_calls, delivered = [], []

    async def cloud(params):
        cloud_calls.append(sorted(p['did'] for p in params))
        return [{**p, 'value': 1} for p in params]
    client._http = SimpleNamespace(get_props_async=AsyncMock(side_effect=cloud))
    client._miot_lan = SimpleNamespace(
        init_done=lan_online, get_prop_async=AsyncMock(return_value=100))
    client.on_prop_msg = lambda params, ctx: delivered.append(
        (params['did'], params['value']))
    client._cloud_manager = MIoTCloudManager(client)
    client._lan_manager = MIoTLanManager(client)
    return client, cloud_calls, delivered


@pytest.mark.asyncio
@pytest.mark.parametrize('mode,lan_online', [
    (CtrlMode.AUTO, True), (CtrlMode.AUTO, False), (CtrlMode.CLOUD, False)])
async def test_cloud_first_reads_everything_from_the_cloud(
        mode, lan_online) -> None:
    client, cloud_calls, delivered = _cycle(mode, lan_online)
    await client._MIoTClient__refresh_props_handler()
    assert cloud_calls == [['m', 'n']]
    assert sorted(delivered) == [('m', 1), ('n', 1)]


@pytest.mark.asyncio
async def test_local_first_cloud_leaves_the_miio_property_to_the_lan() -> None:
    client, cloud_calls, _ = _cycle(CtrlMode.AUTO, True, 'local_first')
    assert await client._cloud_manager.refresh_props()
    assert cloud_calls == [['n']]
    assert 'm|2|2' in client._refresh_props_list


@pytest.mark.asyncio
@pytest.mark.parametrize('lan_online,gw_reads', [(True, False), (False, True)],
                         ids=['lan', 'lan-gone'])
async def test_after_a_cloud_miss_the_gateway_leaves_it_to_the_lan(
        lan_online, gw_reads) -> None:
    client, calls = _poll(lan_online, [(2, 2)])
    client._refresh_props_cloud_missed.add('1|2|2')
    assert await client._lan_manager.refresh_props_from_gw() is gw_reads
    if gw_reads:
        assert calls == [('gw', 2, 2)]
    else:
        assert await client._lan_manager.refresh_props_from_lan()
        assert calls == [('lan', 2, 2)]


@pytest.mark.asyncio
async def test_cloud_first_behind_a_hub_reads_what_the_cloud_missed_by_lan(
        ) -> None:
    """The hub does not know the two properties outside the catalog. Asked
    before the LAN, it failed on them, and each failure spent one of the
    three attempts: one of the two was given up before the LAN read it."""
    client, _, _ = _cycle(CtrlMode.AUTO, True)
    client._device_list_gateway = {
        d: {'online': True, 'group_id': 'g'} for d in ('m', 'n')}
    hub = SimpleNamespace(get_prop_async=AsyncMock(return_value=None))
    client._mips_local = {'g': hub}
    client._refresh_props_list.update({
        'm|2|4': {'did': 'm', 'siid': 2, 'piid': 4},
        'm|2|5': {'did': 'm', 'siid': 2, 'piid': 5}})

    def cloud(params):
        return [{**p, 'value': 1} for p in params
                if (p['siid'], p['piid']) not in {(2, 4), (2, 5)}]
    client._http = SimpleNamespace(get_props_async=AsyncMock(side_effect=cloud))
    read = []
    client.on_prop_msg = lambda params, ctx: read.append(
        f"{params['did']}|{params['siid']}|{params['piid']}")
    for _ in range(20):
        if not client._refresh_props_list:
            break
        await client._MIoTClient__refresh_props_handler()
    assert sorted(read) == ['m|2|2', 'm|2|4', 'm|2|5', 'n|2|1']
    hub.get_prop_async.assert_not_awaited()


# --- the gateway and the LAN in one refresh cycle --------------------------

def _shared_cycle(mode, priority='cloud_first', gateway=True):
    """A MIIO device 'm' online over the LAN, a plain 'p' behind the
    gateway and 'c', which only the cloud reads."""
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._ctrl_mode = mode
    client._entry_data = {'poll_priority': priority}
    client._device_list_cache = {
        'm': {'model': SYNTH}, 'p': {'model': PLAIN}, 'c': {'model': PLAIN}}
    client._device_list_lan = {'m': {'online': True}}
    client._device_list_gateway = {
        d: {'online': True, 'group_id': 'g'} for d in ('m', 'p')
    } if gateway else {}
    client._mips_local = {'g': SimpleNamespace(
        get_prop_async=AsyncMock(return_value=1))} if gateway else {}
    client._network = SimpleNamespace(network_status=True)

    async def cloud(params):
        return [{**p, 'value': 3} for p in params if p['did'] == 'c']

    async def lan(did, siid, piid, timeout_ms):
        # The LAN layer answers only for the devices it serves
        del siid, piid, timeout_ms
        online = client._device_list_lan.get(did, {}).get('online')
        return 2 if online else None

    client._http = SimpleNamespace(get_props_async=AsyncMock(side_effect=cloud))
    client._miot_lan = SimpleNamespace(
        init_done=True, get_prop_async=AsyncMock(side_effect=lan))
    client._refresh_props_list = {}
    client._refresh_props_attempts = {}
    client._refresh_props_cloud_missed = set()
    client._refresh_props_retry_count = 0
    client._refresh_props_attempted = False
    client._refresh_props_timer = None
    client._main_loop = SimpleNamespace(call_later=MagicMock())
    client._create_tracked_task = MagicMock()
    client._cloud_manager = MIoTCloudManager(client)
    client._lan_manager = MIoTLanManager(client)
    client.read = []
    client.on_prop_msg = lambda params, ctx: client.read.append(
        f"{params['did']}|{params['piid']}")
    return client


def _enqueue(client, did, piids):
    for piid in piids:
        client._refresh_props_list[f'{did}|2|{piid}'] = {
            'did': did, 'siid': 2, 'piid': piid}


async def _run_cycles(client, count):
    for _ in range(count):
        await client._MIoTClient__refresh_props_handler()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode,priority', [
    (CtrlMode.LOCAL, 'cloud_first'), (CtrlMode.LOCAL, 'local_first'),
    (CtrlMode.AUTO, 'local_first')])
async def test_a_busy_gateway_does_not_hold_back_the_lan(
        mode, priority) -> None:
    """While the gateway read other devices, the cycle stopped at it and
    the LAN got no turn: nobody read the yielded properties."""
    client = _shared_cycle(mode, priority)
    _enqueue(client, 'p', range(1, 11))
    _enqueue(client, 'm', range(1, 4))
    await _run_cycles(client, 3)
    assert sorted(k for k in client.read if k[0] == 'm') == [
        'm|1', 'm|2', 'm|3']
    assert [k for k in client.read if k[0] == 'p'] == ['p|1', 'p|2', 'p|3']
    # The gateway was not asked for the MIIO device's properties
    assert all(c.kwargs['did'] == 'p'
               for c in client._mips_local['g'].get_prop_async.await_args_list)


@pytest.mark.asyncio
async def test_the_cloud_waits_while_a_local_reader_reads() -> None:
    client = _shared_cycle(CtrlMode.AUTO, 'local_first')
    _enqueue(client, 'p', [1])
    _enqueue(client, 'c', [1])
    await _run_cycles(client, 1)
    assert client.read == ['p|1']
    client._http.get_props_async.assert_not_awaited()
    assert client._main_loop.call_later.call_args.args[0] == (
        REFRESH_PROPS_DELAY)
    await _run_cycles(client, 1)
    assert client.read == ['p|1', 'c|1']


@pytest.mark.asyncio
async def test_a_raising_reader_does_not_undo_a_read() -> None:
    client = _shared_cycle(CtrlMode.AUTO, 'local_first')
    _enqueue(client, 'p', [1])
    _enqueue(client, 'c', [1])
    client._lan_manager.refresh_props_from_lan = AsyncMock(
        side_effect=RuntimeError('boom'))
    await _run_cycles(client, 1)
    assert client.read == ['p|1']
    client._http.get_props_async.assert_not_awaited()
    assert client._main_loop.call_later.call_args.args[0] == (
        REFRESH_PROPS_DELAY)


@pytest.mark.asyncio
async def test_cloud_first_a_busy_gateway_does_not_hold_back_a_cloud_miss(
        ) -> None:
    """The cloud did not return the property and is unreachable; the
    gateway is busy with other devices and yields it to the LAN."""
    client = _shared_cycle(CtrlMode.AUTO, 'cloud_first')
    client._network.network_status = False
    _enqueue(client, 'p', range(1, 11))
    _enqueue(client, 'm', [1])
    client._refresh_props_cloud_missed.add('m|2|1')
    await _run_cycles(client, 1)
    assert client.read == ['p|1', 'm|1']


@pytest.mark.asyncio
@pytest.mark.parametrize('gateway', [True, False],
                         ids=['gateway', 'no-gateway'])
async def test_behind_a_gateway_the_lan_reads_only_miio_devices(
        gateway) -> None:
    """Behind a gateway the LAN layer does not serve plain devices, but the
    client keeps their old LAN records. The LAN reader took their
    properties, and every read failed: an error in the log and a spent
    attempt."""
    client = _shared_cycle(CtrlMode.LOCAL, gateway=gateway)
    client._device_list_lan['p'] = {'online': False}
    _enqueue(client, 'p', [1])
    await client._lan_manager.refresh_props_from_lan()
    if gateway:
        client._miot_lan.get_prop_async.assert_not_awaited()
        assert 'p|2|1' in client._refresh_props_list
        assert not client._refresh_props_attempts
    else:
        # Without a gateway: as before
        client._miot_lan.get_prop_async.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_cloud_miss_is_not_left_to_a_lan_that_cannot_read_it() -> None:
    """A device not behind the gateway, with an old LAN record: the cloud
    did not return it, and it kept waiting for a LAN that does not read
    it."""
    client = _shared_cycle(CtrlMode.AUTO, 'cloud_first')
    client._device_list_cache['q'] = {'model': PLAIN}
    client._device_list_lan['q'] = {'online': False}
    _enqueue(client, 'q', [1])
    _enqueue(client, 'c', [1])
    await _run_cycles(client, 1)
    assert not client._refresh_props_list
    assert not client._refresh_props_cloud_missed
    client._miot_lan.get_prop_async.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_malformed_queue_entry_does_not_break_the_readers() -> None:
    """The gateway and LAN readers drop a queue entry without a piid, as
    before, and read the rest."""
    client = _shared_cycle(CtrlMode.LOCAL)
    client._refresh_props_list['m|2|x'] = {'did': 'm', 'siid': 2}
    _enqueue(client, 'm', [1])
    _enqueue(client, 'p', [1])
    await _run_cycles(client, 1)
    assert sorted(client.read) == ['m|1', 'p|1']
    assert not client._refresh_props_list


# --- the LAN layer alongside the gateway (real MIoTLan) ------------------

class _Loop:
    """The LAN thread's loop, run inline."""

    def call_soon_threadsafe(self, fn, *args):
        fn(*args)

    def call_later(self, *_a, **_k):
        return SimpleNamespace(cancel=lambda: None)

    def run_forever(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass


class _Thread:
    def __init__(self, target=None):
        self.target = target
    name = ''
    daemon = False

    def start(self):
        pass

    def join(self):
        pass


class _Mdns:
    def __init__(self, visible):
        self.services = {'g1': {}} if visible else {}

    def sub_service_change(self, key, group_id, handler):
        pass

    def get_services(self, group_id=None):  # pylint: disable=unused-argument
        return dict(self.services)


@pytest.fixture(name='inline_lan_thread')
def fixture_inline_lan_thread():
    with patch.object(miot_lan_module, 'threading',
                      SimpleNamespace(Thread=_Thread)), \
            patch.object(asyncio, 'new_event_loop', _Loop):
        yield


def _layer(gateway_visible):
    mdns = _Mdns(gateway_visible)
    lan = MIoTLan(
        net_ifs=['eth0'],
        network=SimpleNamespace(network_info={'eth0': {}},
                                sub_network_info=lambda key, handler: None),
        mips_service=mdns, loop=asyncio.get_running_loop())
    events = []

    async def on_state(did, state, ctx):  # pylint: disable=unused-argument
        events.append((did, state))
    return lan, mdns, events, on_state


def _owner(lan, models, uid='uid'):
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._ctrl_mode = CtrlMode.AUTO
    client._uid = uid
    client._cloud_server = 'cn'
    client._device_list_cache = {
        str(i): {'model': m} for i, m in enumerate(models, 1)}
    client._device_list_cloud = {}
    client._device_list_gateway = {}
    client._device_list_lan = {}
    client._sub_source_list = {}
    client._storage = SimpleNamespace(save_async=AsyncMock(return_value=True))
    client._display_devs_notify = False
    client._miot_lan = lan
    return client


async def _start(client):
    """What init_async does for the LAN layer: report, then vote."""
    await client._MIoTClient__report_miio_async()
    await client._miot_lan.vote_for_lan_ctrl_async(
        f'{client._uid}-{client._cloud_server}', True)


async def _unload(client):
    """deinit_async of a client that has only the LAN layer to leave."""
    client._network = SimpleNamespace(unsub_network_status=lambda key: None)
    client._refresh_props_timer = client._refresh_cloud_devices_timer = None
    client._refresh_token_timer = client._refresh_cert_timer = None
    client._show_devices_changed_notify_timer = None
    client._refresh_props_list, client._refresh_props_attempts = {}, {}
    client._refresh_props_cloud_missed = set()
    client._mips_cloud = client._oauth = client._http = None
    client._mips_service = SimpleNamespace(
        unsub_service_change=lambda key: None)
    client._mips_local, client._mips_local_state_changed_timers = {}, {}
    client._mips_local_refresh_retry_counts = {}
    client._central_disconnect_timers = {}
    client._central_disconnect_notified = set()
    client._persistence_notify = lambda *args: None
    client._background_tasks = set()
    await client.deinit_async()


def _offer(lan, models):
    lan.update_devices({str(i): {'token': TOKEN, 'model': m, 'ip': None,
                                 'connect_type': 0}
                        for i, m in enumerate(models, 1)})


async def _settle():
    for _ in range(3):
        await asyncio.sleep(0)


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_a_gateway_found_after_start_keeps_the_layer_for_miio() -> None:
    lan, mdns, events, on_state = _layer(gateway_visible=False)
    await _start(_owner(lan, [SYNTH, PLAIN]))
    assert lan.init_done and not lan._miio_only
    _offer(lan, [SYNTH, PLAIN])
    assert set(lan._lan_devices) == {'1', '2'}
    for device in lan._lan_devices.values():
        device._online = True
    lan.sub_device_state(key='k', handler=on_state)
    mdns.services = {'g1': {}}                       # the hub answers mDNS
    await lan._MIoTLan__on_mips_service_change('g1', None, {})
    await _settle()
    assert lan.init_done and lan._miio_only
    assert set(lan._lan_devices) == {'1'}
    # the plain device goes offline here and over to the gateway
    assert events == [('2', {'online': False, 'push_available': False})]


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_behind_a_gateway_only_miio_devices_join() -> None:
    lan, _, _, _ = _layer(gateway_visible=True)
    owner = _owner(lan, [SYNTH, PLAIN])
    await _start(owner)
    assert lan.init_done and lan._miio_only
    _offer(lan, [SYNTH, PLAIN])
    assert set(lan._lan_devices) == {'1'}
    # the last MIIO device goes: nothing left to serve behind the hub
    await owner.remove_device_async('1')
    assert not lan.init_done


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_a_gateway_without_miio_keeps_the_layer_down() -> None:
    lan, _, _, _ = _layer(gateway_visible=True)
    await _start(_owner(lan, [PLAIN]))
    assert not lan.init_done


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_without_a_gateway_losing_miio_devices_keeps_the_layer() -> None:
    """Without a gateway every device needs the layer: a "no MIIO" report
    does not stop it."""
    lan, _, _, _ = _layer(gateway_visible=False)
    owner = _owner(lan, [SYNTH, PLAIN])
    await _start(owner)
    await owner.remove_device_async('1')
    assert lan.init_done and not lan._miio_only


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_an_offline_start_behind_a_gateway_starts_the_layer() -> None:
    """Offline, the cloud device list is not refreshed: the client's start
    itself reports the MIIO devices to the layer, and the layer behind the
    gateway starts and gets them."""
    lan, _, _, _ = _layer(gateway_visible=True)
    with patch.object(MIoTClient, '__init__', lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._uid, client._cloud_server = 'uid', 'cn'
    client._ctrl_mode = CtrlMode.LOCAL
    client._entry_data = {'uuid': 'u', 'home_selected': {}}
    client._main_loop = asyncio.get_running_loop()
    client._storage = SimpleNamespace(load_user_config_async=AsyncMock(
        return_value={'auth_info': dict.fromkeys(
            ('access_token', 'refresh_token', 'mac_key'), 'x' * 12)}))
    client._network = SimpleNamespace(
        network_status=False, sub_network_status=MagicMock())
    client._miot_lan = lan
    client._device_list_lan = {}
    client._refresh_cloud_devices_timer = None

    async def load_cache():
        client._device_list_cache = {
            '1': {'token': TOKEN, 'model': SYNTH, 'connect_type': 0}}
    with patch.multiple(
            'custom_components.xiaomi_home.miot.miot_client',
            MIoTI18n=MagicMock(return_value=SimpleNamespace(
                init_async=AsyncMock())),
            MIoTOauthClient=MagicMock(), MIoTHttpClient=MagicMock(),
            MIoTCert=MagicMock(), MipsCloudClient=MagicMock(
                return_value=MagicMock(disconnect_async=AsyncMock()))), \
            patch.object(MIoTClient, '_MIoTClient__load_cache_device_async',
                         AsyncMock(side_effect=load_cache)), \
            patch.object(MIoTClient,
                         '_MIoTClient__request_show_devices_changed_notify'):
        await client.init_async()
    await _settle()
    assert lan.init_done and lan._miio_only
    assert set(lan._lan_devices) == {'1'}


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_accounts_report_together_in_any_order() -> None:
    lan, _, _, _ = _layer(gateway_visible=True)
    await lan.vote_for_lan_ctrl_async('a', True)      # vote before report
    await lan.set_miio_required_async('a', True)
    await lan.set_miio_required_async('b', False)
    await lan.vote_for_lan_ctrl_async('b', True)
    assert lan.init_done
    await lan.set_miio_required_async('a', False)
    assert not lan.init_done
    # While any account has MIIO devices, the layer keeps running
    await lan.set_miio_required_async('a', True)
    await lan.set_miio_required_async('b', True)
    await lan.set_miio_required_async('a', False)
    assert lan.init_done


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_an_unloaded_account_withdraws_its_report() -> None:
    """Otherwise an account without MIIO devices kept the layer running
    behind the hub."""
    lan, _, _, _ = _layer(gateway_visible=True)
    miio_owner = _owner(lan, [SYNTH], uid='a')
    await _start(miio_owner)
    await _start(_owner(lan, [PLAIN], uid='b'))
    assert lan.init_done
    await _unload(miio_owner)
    assert not lan.init_done


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_a_non_cn_account_lifts_the_miio_only_scope() -> None:
    lan, _, _, _ = _layer(gateway_visible=True)
    await _start(_owner(lan, [SYNTH]))
    assert lan._miio_only
    lan.set_ignore_mips_service(True)
    _offer(lan, [SYNTH, PLAIN])
    assert set(lan._lan_devices) == {'1', '2'}


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_a_non_cn_account_from_the_start_serves_every_device() -> None:
    lan, _, _, _ = _layer(gateway_visible=True)
    lan.set_ignore_mips_service(True)
    await _start(_owner(lan, [SYNTH]))
    await _settle()
    assert lan.init_done and not lan._miio_only
    _offer(lan, [SYNTH, PLAIN])
    assert set(lan._lan_devices) == {'1', '2'}


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
@pytest.mark.parametrize('gateway', [True, False], ids=['narrowed', 'full'])
async def test_lifting_the_scope_asks_clients_to_offer_again(gateway) -> None:
    """The narrowed layer skipped the client's plain devices: once the
    limit is lifted, clients offer them again. Without narrowing: as
    before."""
    lan, _, _, _ = _layer(gateway_visible=gateway)
    await _start(_owner(lan, [SYNTH]))
    _offer(lan, [SYNTH, PLAIN])
    states = []

    async def on_lan_state(state):
        states.append(state)
        _offer(lan, [SYNTH, PLAIN])
    lan.sub_lan_state(key='k', handler=on_lan_state)
    lan.set_ignore_mips_service(True)
    await _settle()
    assert set(lan._lan_devices) == {'1', '2'}
    assert states == ([True] if gateway else [])


@pytest.mark.asyncio
@pytest.mark.usefixtures('inline_lan_thread')
async def test_cloud_mode_reports_no_miio_devices() -> None:
    lan, _, _, _ = _layer(gateway_visible=True)
    owner = _owner(lan, [SYNTH])
    owner._ctrl_mode = CtrlMode.CLOUD
    await owner._MIoTClient__report_miio_async()
    assert not lan._miio_required_map
