"""The cloud connection comes back when the network does."""
# pylint: disable=protected-access
import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from custom_components.xiaomi_home.miot.miot_client import MIoTClient
from custom_components.xiaomi_home.miot.miot_mips import (
    MipsCloudClient, _MipsClient)


def _client(mips, expires_in: int = 1000) -> MIoTClient:
    with patch.object(MIoTClient, "__init__", lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._uid, client._cloud_server = "u1", "cn"
    client._main_loop = asyncio.get_running_loop()
    client._background_tasks = set()
    client._network = SimpleNamespace(network_status=True)
    client._mips_cloud = mips
    client._http = MagicMock()
    client._oauth = MagicMock()
    client._storage = MagicMock()
    client._storage.load_user_config_async = AsyncMock(return_value={
        "auth_info": {"expires_ts": int(time.time()) + expires_in,
                      "access_token": "a", "refresh_token": "r"}})
    client._storage.update_user_config_async = AsyncMock(return_value=True)
    client._refresh_token_timer = client._refresh_cloud_devices_timer = None
    client._refresh_token_retry_delay = 0.01
    client.refresh_user_cert_async = AsyncMock()
    client._refresh_props_list = {}
    client._refresh_props_failed_routes = set()
    client._refresh_props_timer = None
    for name in ("show_client_error_notify", "request_refresh_cloud_devices",
                 "request_show_devices_changed_notify"):
        setattr(client, f"_MIoTClient__{name}", MagicMock())
    return client


async def _network(client, status: bool) -> None:
    client._network.network_status = status
    await client._MIoTClient__on_network_status_changed(status)


@pytest.mark.asyncio
@pytest.mark.parametrize("network_status", [True, False])
async def test_a_login_that_is_renewed_late_connects_the_cloud(
        network_status) -> None:
    """The login was due when the network came up, and its server could not
    be reached yet. The timer renewed it, but the cloud stayed disconnected
    until the next change of the network."""
    client = _client(MagicMock(disconnect_async=AsyncMock()), expires_in=0)
    client._oauth.refresh_access_token_async = AsyncMock(side_effect=[
        aiohttp.ClientConnectionError("the router is still starting"),
        {"expires_ts": int(time.time()) + 1000,
         "access_token": "a2", "refresh_token": "r2"}])
    refresh_devices = client._MIoTClient__request_refresh_cloud_devices

    await _network(client, True)
    client._mips_cloud.connect.assert_not_called()
    client._network.network_status = network_status
    await asyncio.sleep(0.1)

    client._mips_cloud.update_access_token.assert_called_once_with(
        access_token="a2")
    # Not while the network is down: its return connects
    assert client._mips_cloud.connect.call_count == int(network_status)
    assert refresh_devices.call_count == int(network_status)
    client._refresh_token_timer.cancel()


@pytest.mark.asyncio
async def test_a_short_outage_does_not_leave_the_cloud_disconnected() -> None:
    """Closing the old connection waits for its thread, which can be stuck
    in a connect. The network came back before that, connect() found the
    old thread and did nothing, and then it ended."""
    release = threading.Event()
    threads: list[threading.Thread] = []

    def loop_thread(self) -> None:
        threads.append(threading.current_thread())
        if len(threads) == 1:
            release.wait(5)
        self._internal_loop.run_forever()

    with patch.object(_MipsClient, "_MipsClient__mips_loop_thread",
                      loop_thread):
        mips = MipsCloudClient(
            uuid="u", cloud_server="cn", app_id="a", token="t",
            loop=asyncio.get_running_loop())
        client = _client(mips)
        await _network(client, True)
        down = asyncio.create_task(_network(client, False))
        await asyncio.sleep(0.05)
        up = asyncio.create_task(_network(client, True))
        await asyncio.sleep(0.05)
        release.set()
        await asyncio.gather(down, up)

        assert len(threads) == 2
        assert mips._mips_thread is threads[1]
        assert threads[1].is_alive()

        # An unloaded entry stays disconnected, whatever is still under way
        await mips.deinit_async()
        await client._MIoTClient__connect_cloud_async()
        assert mips._mips_thread is None
        assert len(threads) == 2
    client._refresh_token_timer.cancel()
