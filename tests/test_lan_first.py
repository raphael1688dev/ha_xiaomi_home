"""Devices whose gateway route reports stale values use the LAN.

The central hub gateway answered reads of a xiaomi.fishbowl.m200 with an
old value and did not forward its property changes, while the device sent
them over the LAN, which the client dropped because the device was
subscribed through the gateway.
"""
# pylint: disable=protected-access
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.xiaomi_home.miot.miot_client import (
    CtrlMode, MIoTClient)
from custom_components.xiaomi_home.miot.miot_lan_manager import (
    MIoTLanManager)

DID = "2244952074"


def _client(model: str = "xiaomi.fishbowl.m200",
            lan_online: bool = True) -> MIoTClient:
    with patch.object(MIoTClient, "__init__", lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._ctrl_mode = CtrlMode.AUTO
    client._device_list_cache = {DID: {"did": DID, "model": model}}
    client._device_list_cloud = {DID: {"online": True}}
    client._device_list_gateway = {DID: {
        "did": DID, "online": True, "specv2_access": True,
        "push_available": True, "group_id": "g1"}}
    client._device_list_lan = {DID: {
        "online": lan_online, "push_available": lan_online}}
    gateway = MagicMock()
    gateway.set_prop_async = AsyncMock(return_value={"code": 0})
    gateway.get_prop_async = AsyncMock(return_value=False)
    gateway.action_async = AsyncMock(return_value={"code": 0, "out": []})
    client._mips_local = {"g1": gateway}
    client._miot_lan = MagicMock(init_done=True)
    client._miot_lan.set_prop_async = AsyncMock(return_value={"code": 0})
    client._miot_lan.get_prop_async = AsyncMock(return_value=True)
    client._miot_lan.action_async = AsyncMock(
        return_value={"code": 0, "out": []})
    client._mips_cloud = MagicMock()
    client._sub_source_list = {}
    client._entry_data = {"poll_priority": "local_first"}
    return client


@pytest.mark.asyncio
async def test_a_lan_first_model_is_controlled_and_read_over_the_lan() -> None:
    client = _client()
    gateway = client._mips_local["g1"]

    assert client.get_device_control_path(DID) == "LAN"
    assert await client.set_prop_async(DID, 2, 1, True)
    assert await client.get_prop_async(DID, 2, 1) is True
    await client.action_async(DID, 2, 1, [])

    client._miot_lan.set_prop_async.assert_awaited_once()
    client._miot_lan.action_async.assert_awaited_once()
    gateway.set_prop_async.assert_not_awaited()
    gateway.get_prop_async.assert_not_awaited()
    gateway.action_async.assert_not_awaited()


def test_a_lan_first_model_takes_its_pushes_from_the_lan() -> None:
    client = _client()
    client._MIoTClient__update_device_msg_sub(did=DID)
    assert client._sub_source_list[DID] == "lan"
    client._miot_lan.sub_prop.assert_called_once()
    client._mips_local["g1"].sub_prop.assert_not_called()


@pytest.mark.asyncio
async def test_the_gateway_stays_in_use_when_the_lan_is_offline() -> None:
    client = _client(lan_online=False)
    assert client.get_device_control_path(DID) == "Gateway"
    assert await client.set_prop_async(DID, 2, 1, True)
    client._mips_local["g1"].set_prop_async.assert_awaited_once()
    client._MIoTClient__update_device_msg_sub(did=DID)
    assert client._sub_source_list[DID] == "g1"


@pytest.mark.asyncio
async def test_other_models_keep_the_gateway_first() -> None:
    client = _client(model="zhimi.fan.za5")
    assert not client.prefers_lan(DID)
    assert client.get_device_control_path(DID) == "Gateway"
    assert await client.set_prop_async(DID, 2, 1, True)
    client._mips_local["g1"].set_prop_async.assert_awaited_once()
    client._miot_lan.set_prop_async.assert_not_awaited()
    client._MIoTClient__update_device_msg_sub(did=DID)
    assert client._sub_source_list[DID] == "g1"


@pytest.mark.asyncio
async def test_the_gateway_refresh_leaves_a_lan_first_device_to_the_lan(
) -> None:
    client = _client()
    key = f"{DID}|2|1"
    queue = {key: {"did": DID, "siid": 2, "piid": 1}}
    refresh = MagicMock(
        refresh_props_list=queue,
        device_list_gateway=client._device_list_gateway,
        device_list_lan=client._device_list_lan,
        mips_local=client._mips_local, miot_lan=client._miot_lan,
        prefers_lan=client.prefers_lan)
    manager = MIoTLanManager(refresh)

    assert not await manager.refresh_props_from_gw()
    assert key in queue
    client._mips_local["g1"].get_prop_async.assert_not_called()

    assert await manager.refresh_props_from_lan()
    refresh.on_prop_msg.assert_called_once()
    assert refresh.on_prop_msg.call_args.kwargs["params"]["value"] is True
