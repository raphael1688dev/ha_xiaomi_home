"""The property refresh queue: every queued property reaches a reader.

Rewritten from XiaoMi/ha_xiaomi_home#1862. These drive the client's real
refresh handler with the real cloud and gateway/LAN managers.
"""
# pylint: disable=protected-access
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.xiaomi_home.miot import (
    miot_client, miot_cloud_manager)
from custom_components.xiaomi_home.miot.miot_client import (
    CtrlMode, MIoTClient, REFRESH_PROPS_RETRY_DELAY)
from custom_components.xiaomi_home.miot.miot_cloud_manager import (
    MIoTCloudManager)
from custom_components.xiaomi_home.miot.miot_lan_manager import (
    MIoTLanManager)

DID = "dev1"


def _client(cloud, lan_values: dict, *, local: bool = True,
            ctrl_mode=CtrlMode.AUTO, priority="cloud_first"):
    with patch.object(MIoTClient, "__init__", lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._refresh_props_list = {}
    client._refresh_props_timer = None
    client._refresh_props_retry_count = 0
    client._refresh_props_failed = {}
    client._refresh_props_failed_routes = set()
    client._refresh_props_attempted = False
    client._refresh_props_cloud_resume = 0
    client._ctrl_mode = ctrl_mode
    client._entry_data = {"poll_priority": priority}
    client._main_loop = MagicMock()
    client._create_tracked_task = MagicMock()
    client._network = SimpleNamespace(network_status=True)
    client._http = SimpleNamespace(get_props_async=cloud)

    async def lan_get(did, siid, piid, timeout_ms):
        del did, siid, timeout_ms
        return lan_values.get(piid)

    client._miot_lan = SimpleNamespace(
        init_done=True, get_prop_async=AsyncMock(side_effect=lan_get))
    client._device_list_lan = {DID: {"online": True}} if local else {}
    client._device_list_gateway = {}
    client._mips_local = {}
    client._device_list_cache = {DID: {}}
    client._cloud_manager = MIoTCloudManager(client)
    client._lan_manager = MIoTLanManager(client)
    client.delivered = []
    client.on_prop_msg = lambda params, ctx: client.delivered.append(
        (params["piid"], params["value"]))
    for piid in range(1, 7):
        client.request_refresh_prop(did=DID, siid=2, piid=piid)
    return client


async def _drain(client, max_cycles: int = 40) -> int:
    handler = client._MIoTClient__refresh_props_handler
    for cycle in range(max_cycles):
        if not client._refresh_props_list:
            return cycle
        await handler()
    raise AssertionError("the refresh queue did not drain")


def _cloud_reply(*results):
    return AsyncMock(return_value=[
        {"did": DID, "siid": 2, **r} for r in results])


@pytest.mark.asyncio
async def test_properties_the_cloud_misses_are_read_locally() -> None:
    """The cloud returned property 1, an error for 2 and nothing for 3-6.
    Only 1 used to be delivered: the rest were dropped, and the handler
    stopped after the cloud's success without asking the LAN."""
    cloud = _cloud_reply({"piid": 1, "value": 10},
                         {"piid": 2, "code": -704010000})
    client = _client(cloud, {p: p * 10 for p in range(2, 7)})
    await _drain(client)

    assert sorted(client.delivered) == [(p, p * 10) for p in range(1, 7)]
    cloud.assert_awaited_once()  # missed ones are not asked for again
    assert not client._refresh_props_failed


@pytest.mark.asyncio
async def test_failing_properties_do_not_crowd_out_unread_ones() -> None:
    """Cloud timeout; the LAN reads one property per device per cycle and
    fails on 1-4. The shared retry limit used to clear 5-6 before their
    first read."""
    cloud = AsyncMock(side_effect=TimeoutError())
    client = _client(cloud, {5: 50, 6: 60})
    await _drain(client)

    assert sorted(client.delivered) == [(5, 50), (6, 60)]
    # 1-4 were each read three times by the LAN, then given up
    reads = [c.kwargs["piid"]
             for c in client._miot_lan.get_prop_async.await_args_list]
    assert sorted(reads) == sorted([1, 2, 3, 4] * 3 + [5, 6])


@pytest.mark.asyncio
async def test_cloud_misses_without_a_local_reader_are_dropped() -> None:
    cloud = _cloud_reply({"piid": 1, "value": 10})
    client = _client(cloud, {}, local=False)
    await _drain(client)

    assert client.delivered == [(1, 10)]
    cloud.assert_awaited_once()


@pytest.mark.asyncio
async def test_cloud_control_mode_never_hands_misses_to_the_lan() -> None:
    cloud = _cloud_reply({"piid": 1, "value": 10})
    client = _client(cloud, {p: p for p in range(1, 7)},
                     ctrl_mode=CtrlMode.CLOUD)
    await _drain(client)

    assert client.delivered == [(1, 10)]
    client._miot_lan.get_prop_async.assert_not_awaited()


@pytest.mark.asyncio
async def test_nothing_to_read_with_gives_up_after_three_idle_cycles() -> None:
    """Cloud down and no local reader: retried a few times, then dropped,
    instead of retrying forever."""
    cloud = AsyncMock(side_effect=TimeoutError())
    client = _client(cloud, {}, local=False)
    cycles = await _drain(client)

    assert not client.delivered
    assert cycles == 4
    assert not client._refresh_props_list


@pytest.mark.asyncio
async def test_all_reads_succeeding_is_unchanged() -> None:
    cloud = _cloud_reply(*({"piid": p, "value": p} for p in range(1, 7)))
    client = _client(cloud, {})
    cycles = await _drain(client)

    assert sorted(client.delivered) == [(p, p) for p in range(1, 7)]
    assert cycles == 1


CAMERA = "cam1"


def _reply_all(params):
    return [{**p, "value": p["piid"]} for p in params]


@pytest.mark.asyncio
async def test_limited_model_is_asked_for_in_batches() -> None:
    """chuangmi.camera.81ac1 fails every property when one request asks
    for more than 8 of them (XiaoMi/ha_xiaomi_home#1908); the rest of its
    queue waits for the next request, other devices are not limited."""
    cloud = AsyncMock(side_effect=_reply_all)
    client = _client(cloud, {}, local=False)
    client._device_list_cache[CAMERA] = {"model": "chuangmi.camera.81ac1"}
    for piid in range(1, 18):
        client.request_refresh_prop(did=CAMERA, siid=2, piid=piid)
    await _drain(client)

    per_request = [
        sorted((p["did"], p["piid"]) for p in c.kwargs["params"])
        for c in cloud.await_args_list]
    assert [sum(did == CAMERA for did, _ in r) for r in per_request] == [
        8, 8, 1]
    assert [sum(did == DID for did, _ in r) for r in per_request] == [
        6, 0, 0]
    assert len(client.delivered) == 6 + 17
    assert not client._refresh_props_failed


@pytest.mark.asyncio
async def test_limited_model_misses_are_asked_for_again() -> None:
    """A miss of a limited model is asked for again, up to the attempt
    limit, instead of being dropped after one miss like other cloud-only
    devices, and a value that comes with an error code is not used."""
    cloud = AsyncMock(side_effect=[
        [{"did": CAMERA, "siid": 2, "piid": 1, "value": 1},
         {"did": CAMERA, "siid": 2, "piid": 2, "code": -704220043,
          "value": False}],
        [{"did": CAMERA, "siid": 2, "piid": 2, "value": 2}],
        [{"did": CAMERA, "siid": 2, "piid": 3, "value": 3}],
    ])
    client = _client(cloud, {}, local=False)
    client._refresh_props_list.clear()
    client._device_list_cache[CAMERA] = {"model": "chuangmi.camera.81ac1"}
    for piid in range(1, 4):
        client.request_refresh_prop(did=CAMERA, siid=2, piid=piid)
    await _drain(client)

    assert sorted(client.delivered) == [(1, 1), (2, 2), (3, 3)]
    assert cloud.await_count == 3
    assert not client._refresh_props_failed


GATEWAY = "gw1"  # a device that the central hub gateway can read


@pytest.fixture(name="clock")
def _clock_fixture():
    """The time that the client and the cloud refresh see."""
    clock = SimpleNamespace(now=1000.0)
    fake = SimpleNamespace(monotonic=lambda: clock.now)
    with patch.object(miot_client, "time", fake), \
            patch.object(miot_cloud_manager, "time", fake):
        yield clock


def _home(cloud, *, on_lan: bool = False, gateway_props: int = 0,
          gateway_reads=lambda did, piid: piid, ctrl_mode=CtrlMode.AUTO,
          priority="local_first"):
    """A home with a gateway. It reads GATEWAY, which has gateway_props
    properties, and knows DID, which has 6, but cannot reach it."""
    client = _client(cloud, {p: p for p in range(1, 7)}, local=on_lan,
                     ctrl_mode=ctrl_mode, priority=priority)

    async def gateway_get(did, siid, piid, timeout_ms):
        del siid, timeout_ms
        return gateway_reads(did, piid)

    client._mips_local = {"g1": SimpleNamespace(
        get_prop_async=AsyncMock(side_effect=gateway_get))}
    client._device_list_gateway = {
        DID: {"did": DID, "group_id": "g1", "online": False,
              "specv2_access": False},
        GATEWAY: {"did": GATEWAY, "group_id": "g1", "online": True,
                  "specv2_access": True}}
    client._device_list_cache[GATEWAY] = {}
    client._sub_device_state = {}
    client._device_list_cloud = {}
    client._MIoTClient__update_device_msg_sub = MagicMock()
    client.on_prop_msg = lambda params, ctx: client.delivered.append(
        (params["did"], params["piid"]))
    for piid in range(1, gateway_props + 1):
        client.request_refresh_prop(did=GATEWAY, siid=2, piid=piid)
    return client


def _gateway_reads(client, did: str) -> list[int]:
    return [c.kwargs["piid"]
            for c in client._mips_local["g1"].get_prop_async.await_args_list
            if c.kwargs["did"] == did]


async def _run(client, clock, max_cycles: int = 200) -> None:
    """Run the refresh until it stops by itself."""
    for _ in range(max_cycles):
        await client._MIoTClient__refresh_props_handler()
        if client._refresh_props_timer is None:
            return
        clock.now += client._main_loop.call_later.call_args.args[0]
    raise AssertionError("the refresh did not stop")


@pytest.mark.asyncio
@pytest.mark.parametrize("gateway_props", [3, 30])
@pytest.mark.parametrize("ctrl_mode,priority,on_lan", [
    (CtrlMode.AUTO, "cloud_first", False),
    (CtrlMode.AUTO, "cloud_first", True),
    (CtrlMode.AUTO, "local_first", False),
    (CtrlMode.AUTO, "local_first", True),
    (CtrlMode.LOCAL, "cloud_first", True),
])
async def test_every_property_is_read_by_a_source_that_can(
        clock, ctrl_mode, priority, on_lan, gateway_props) -> None:
    """The gateway was asked for the devices of its home that it cannot
    reach, and the next source only when the gateway had delivered nothing.
    With local first polling or local control, their properties used up
    their tries before the LAN or the cloud was asked."""
    client = _home(AsyncMock(side_effect=_reply_all), on_lan=on_lan,
                   gateway_props=gateway_props, ctrl_mode=ctrl_mode,
                   priority=priority)
    await _run(client, clock)

    assert sorted(client.delivered) == sorted(
        [(DID, p) for p in range(1, 7)]
        + [(GATEWAY, p) for p in range(1, gateway_props + 1)])
    assert not _gateway_reads(client, DID)
    assert not client._refresh_props_list
    assert not client._refresh_props_failed


@pytest.mark.asyncio
async def test_local_control_waits_for_a_gateway_that_starts_late(
        clock) -> None:
    """What nothing could read was dropped after 10 s, and nothing asked
    for it again: a device that is online in the cloud does not change its
    state when it comes online at the gateway."""
    client = _home(AsyncMock(), ctrl_mode=CtrlMode.LOCAL)
    await _run(client, clock)
    assert not client.delivered
    assert len(client._refresh_props_list) == 6

    await client._MIoTClient__update_devices_from_gw_async(
        gw_list={DID: {"did": DID, "online": True, "specv2_access": True}},
        group_id="g1", filter_dids=[DID])
    assert client._refresh_props_timer is not None
    await _run(client, clock)

    assert sorted(client.delivered) == [(DID, p) for p in range(1, 7)]


@pytest.mark.asyncio
async def test_a_device_that_comes_online_on_the_lan_is_read(clock) -> None:
    client = _home(AsyncMock(), ctrl_mode=CtrlMode.LOCAL)
    client._device_list_cache[DID]["online"] = True
    await _run(client, clock)
    assert not client.delivered

    await client._MIoTClient__on_lan_device_state_changed(
        DID, {"online": True, "push_available": False}, None)
    assert client._refresh_props_timer is not None
    await _run(client, clock)

    assert sorted(client.delivered) == [(DID, p) for p in range(1, 7)]


@pytest.mark.asyncio
@pytest.mark.parametrize("listed", [True, False])
async def test_a_cloud_miss_waits_for_the_device_list_of_the_gateway(
        clock, listed) -> None:
    """The gateway sends its list a few seconds after it connects, later
    than the first cloud request."""
    client = _home(_cloud_reply({"piid": 1, "value": 1}),
                   priority="cloud_first")
    # As the device cache leaves it
    client._device_list_gateway[DID] = {
        "did": DID, "group_id": "g1", "online": False,
        "push_available": False}
    await _run(client, clock)
    assert client.delivered == [(DID, 1)]
    assert len(client._refresh_props_list) == 5

    await client._MIoTClient__update_devices_from_gw_async(
        gw_list={DID: {"did": DID, "online": True, "specv2_access": True}}
        if listed else {}, group_id="g1", filter_dids=[DID])
    await _run(client, clock)

    assert not client._refresh_props_list
    assert sorted(client.delivered) == [
        (DID, p) for p in (range(1, 7) if listed else [1])]
    client._http.get_props_async.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("priority", ["cloud_first", "local_first"])
async def test_a_cloud_outage_does_not_hold_up_the_gateway(
        clock, priority) -> None:
    """Every cycle waited 30 s for the cloud, and the gateway reads one
    property per device and cycle."""
    async def cloud(params):
        del params
        clock.now += 30
        raise TimeoutError

    client = _home(AsyncMock(side_effect=cloud), gateway_props=30,
                   priority=priority)
    started = clock.now
    while len(client.delivered) < 30:
        await client._MIoTClient__refresh_props_handler()
        clock.now += client._main_loop.call_later.call_args.args[0]

    assert clock.now - started < 60
    await _run(client, clock)
    assert not client._refresh_props_list  # the cloud's are given up


@pytest.mark.asyncio
async def test_a_failed_cloud_request_costs_no_property(clock) -> None:
    """The LAN fails three times to read what the cloud has. The cloud is
    paused after the failed request, but it gets its turn."""
    replies = iter([TimeoutError(), None])

    async def cloud(params):
        clock.now += 30
        if error := next(replies):
            raise error
        return _reply_all(params)

    client = _home(AsyncMock(side_effect=cloud), on_lan=True)
    client._miot_lan.get_prop_async = AsyncMock(return_value=None)
    await _run(client, clock)

    assert sorted(client.delivered) == [(DID, p) for p in range(1, 7)]


@pytest.mark.asyncio
async def test_properties_wait_for_the_network(clock) -> None:
    client = _home(AsyncMock(side_effect=_reply_all), on_lan=True)
    client._miot_lan.get_prop_async = AsyncMock(return_value=None)
    client._network.network_status = False
    await _run(client, clock)
    assert len(client._refresh_props_list) == 6
    lan_reads = client._miot_lan.get_prop_async.await_count
    assert lan_reads == 6 * 3

    client._network.network_status = True
    client._MIoTClient__resume_refresh_props()
    await _run(client, clock)

    assert sorted(client.delivered) == [(DID, p) for p in range(1, 7)]
    assert client._miot_lan.get_prop_async.await_count == lan_reads


@pytest.mark.asyncio
async def test_a_device_that_fails_at_the_gateway_is_left_to_the_cloud(
        clock) -> None:
    """A read without an answer takes 6 s, and all devices of the cycle
    wait for it: one per property of that device."""
    client = _home(AsyncMock(side_effect=_reply_all), gateway_props=30,
                   gateway_reads=lambda did, piid: (
                       None if did == DID else piid))
    client._device_list_gateway[DID].update(online=True, specv2_access=True)
    await _run(client, clock)

    assert len(client.delivered) == 6 + 30
    assert len(_gateway_reads(client, DID)) == 1
    # Only until the queue is empty: the next poll asks the gateway again
    assert not client._refresh_props_failed_routes


@pytest.mark.asyncio
async def test_a_new_request_asks_the_cloud_again(clock) -> None:
    """The cloud leaves out the properties of an offline device. When it
    comes online, its entities ask for them again."""
    client = _home(AsyncMock(return_value=[{"did": DID, "code": -704042011}]),
                   priority="cloud_first")
    del client._device_list_gateway[DID]["specv2_access"]  # not listed yet
    await _run(client, clock)
    assert not client.delivered
    assert len(client._refresh_props_list) == 6

    client._http.get_props_async = AsyncMock(side_effect=_reply_all)
    for piid in range(1, 7):
        client.request_refresh_prop(did=DID, siid=2, piid=piid)
    await _run(client, clock)

    assert sorted(client.delivered) == [(DID, p) for p in range(1, 7)]


@pytest.mark.asyncio
async def test_failed_reads_are_retried_after_a_pause() -> None:
    client = _home(AsyncMock(), on_lan=True, ctrl_mode=CtrlMode.LOCAL)
    client._miot_lan.get_prop_async = AsyncMock(return_value=None)
    await client._MIoTClient__refresh_props_handler()
    assert client._main_loop.call_later.call_args.args[0] == (
        REFRESH_PROPS_RETRY_DELAY)
