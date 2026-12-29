"""LAN control is switched off while devices are online on the LAN."""
# pylint: disable=protected-access
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.xiaomi_home.miot.miot_client import MIoTClient
from custom_components.xiaomi_home.miot.miot_device import MIoTDeviceState


@pytest.mark.asyncio
async def test_every_device_leaves_the_lan() -> None:
    """A device that is new in the account is in the list of the cloud but
    not in the integration. If the LAN had found it too, it raised KeyError
    here, and the devices after it stayed online."""
    with patch.object(MIoTClient, "__init__", lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._uid, client._cloud_server = "u1", "cn"
    client._device_list_cache = {"plug": {"online": True}}
    client._device_list_lan = {
        "new": {"online": True, "push_available": True},
        "plug": {"online": True, "push_available": True}}
    client._device_list_cloud = {
        "new": {"online": True}, "plug": {"online": False}}
    client._device_list_gateway = {}
    client._MIoTClient__update_device_msg_sub = MagicMock()
    client._MIoTClient__request_show_devices_changed_notify = MagicMock()
    handler = MagicMock()
    client._sub_device_state = {
        "plug": SimpleNamespace(handler=handler, handler_ctx=None)}

    await client._MIoTClient__on_miot_lan_state_change(False)

    handler.assert_called_once_with("plug", MIoTDeviceState.OFFLINE, None)
    assert client._device_list_cache["plug"]["online"] is False
    assert not client._device_list_lan
