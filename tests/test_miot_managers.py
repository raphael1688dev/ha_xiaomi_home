"""Unit tests for MIoTLanManager and MIoTCloudManager refresh handling."""
import asyncio
import logging
import pytest
from unittest.mock import AsyncMock, MagicMock
from custom_components.xiaomi_home.miot.const import PROP_MSG_POLLED
from custom_components.xiaomi_home.miot.miot_error import (
    MIoTErrorCode, MIoTHttpError)
from custom_components.xiaomi_home.miot.miot_lan_manager import MIoTLanManager
from custom_components.xiaomi_home.miot.miot_cloud_manager import MIoTCloudManager
from custom_components.xiaomi_home.miot.miot_cloud import MIoTHttpClient


@pytest.mark.asyncio
async def test_lan_manager_coroutine_safety() -> None:
    """Test that MIoTLanManager does not leak coroutines on failure."""
    client = MagicMock()
    client.miot_lan.init_done = True
    client.device_list_lan = {"dev1": {"ip": "192.168.1.100"}}
    client.refresh_props_list = {
        "dev1|2|1": {"did": "dev1", "siid": 2, "piid": 1}
    }
    # Mock get_prop_async returning None (simulating failure)
    client.miot_lan.get_prop_async = AsyncMock(return_value=None)

    manager = MIoTLanManager(client)
    success = await manager.refresh_props_from_lan()

    assert success is False
    # The failed request goes back cleanly, without a 'fut' coroutine object
    client.refresh_prop_failed.assert_called_once_with(
        "dev1|2|1", {"did": "dev1", "siid": 2, "piid": 1})


@pytest.mark.asyncio
async def test_cloud_manager_sanitization_and_coroutine_resilience() -> None:
    """Test that MIoTCloudManager sanitizes dirty items without crashing."""
    client = MagicMock()
    client.is_miio_lan_first.return_value = False
    client.miot_network.network_status = True

    # Simulate refresh_props_list having a contaminated item with extra
    # non-serializable fields
    dummy_coro = asyncio.sleep(0.01)
    client.refresh_props_list = {
        "dev1|2|1": {
            "did": "dev1",
            "siid": 2,
            "piid": 1,
            # Coroutine object that previously broke JSON serialization
            "fut": dummy_coro
        }
    }

    # Mock get_props_async
    async def mock_get_props(params: list):
        # Verify params sent to HTTP is clean
        for p in params:
            assert "fut" not in p
            assert set(p.keys()) == {"did", "siid", "piid"}
        return [{"did": "dev1", "siid": 2, "piid": 1, "value": 100}]

    client.miot_http.get_props_async = AsyncMock(side_effect=mock_get_props)

    manager = MIoTCloudManager(client)
    success = await manager.refresh_props()

    assert success is True
    assert client.on_prop_msg.called
    # Await dummy coro to prevent RuntimeWarning
    await dummy_coro


@pytest.mark.asyncio
async def test_cloud_manager_timeout_handling() -> None:
    """Test that MIoTCloudManager re-queues sanitized items on timeout."""
    client = MagicMock()
    client.is_miio_lan_first.return_value = False
    client.miot_network.network_status = True
    client.refresh_props_list = {
        "dev1|2|1": {"did": "dev1", "siid": 2, "piid": 1}
    }
    client.miot_http.get_props_async = AsyncMock(
        side_effect=TimeoutError("Request timed out"))

    manager = MIoTCloudManager(client)
    success = await manager.refresh_props()

    assert success is False
    assert client.refresh_props_list["dev1|2|1"] == {
        "did": "dev1", "siid": 2, "piid": 1}
    client.refresh_prop_failed.assert_not_called()


def _refresh_client() -> MagicMock:
    client = MagicMock()
    client.is_miio_lan_first.return_value = False
    client.miot_lan.init_done = True
    client.miot_network.network_status = True
    client.device_list_lan = {"dev1": {"ip": "192.168.1.100"}}
    client.device_list_gateway = {"dev1": {"group_id": "g1"}}
    client.prefers_lan.return_value = False
    client.refresh_props_list = {
        "dev1|2|1": {"did": "dev1", "siid": 2, "piid": 1}}
    return client


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["cloud", "gateway", "lan"])
async def test_refreshed_values_are_marked_as_polled(source: str) -> None:
    """Entities tell a poll from a device push by this marker."""
    client = _refresh_client()
    if source == "cloud":
        client.miot_http.get_props_async = AsyncMock(return_value=[
            {"did": "dev1", "siid": 2, "piid": 1, "value": 100}])
        assert await MIoTCloudManager(client).refresh_props()
    elif source == "gateway":
        mips_gw = MagicMock()
        mips_gw.get_prop_async = AsyncMock(return_value=100)
        client.mips_local = {"g1": mips_gw}
        assert await MIoTLanManager(client).refresh_props_from_gw()
    else:
        client.miot_lan.get_prop_async = AsyncMock(return_value=100)
        assert await MIoTLanManager(client).refresh_props_from_lan()

    params = client.on_prop_msg.call_args.kwargs["params"]
    assert params == {"did": "dev1", "siid": 2, "piid": 1, "value": 100,
                      PROP_MSG_POLLED: True}


@pytest.mark.asyncio
@pytest.mark.parametrize("error,message", [
    (MIoTHttpError("mihome api get failed, unauthorized(401)",
                   MIoTErrorCode.CODE_HTTP_INVALID_ACCESS_TOKEN),
     "unauthorized(401)"),
    (MIoTHttpError("mihome api post failed, 503, /app/v2/miotspec/prop/get",
                   status_code=503),
     "server error (5xx)"),
])
async def test_cloud_http_errors_are_warnings(error, message, caplog) -> None:
    """MIoTHttpError is not a MIoTClientError, so these fell through to an
    ERROR with a stack trace on every poll."""
    client = _refresh_client()
    client.miot_http.get_props_async = AsyncMock(side_effect=error)

    with caplog.at_level(logging.WARNING):
        assert await MIoTCloudManager(client).refresh_props() is False

    assert message in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert "dev1|2|1" in client.refresh_props_list


@pytest.mark.asyncio
async def test_digits_in_the_message_are_not_a_server_error(caplog) -> None:
    """5xx used to be found by looking for "500" to "504" in the message,
    so any other error whose text held such digits (a device ID, a
    response snippet) was reported as a cloud outage."""
    client = _refresh_client()
    client.miot_http.get_props_async = AsyncMock(side_effect=MIoTHttpError(
        "mihome api post failed, invalid JSON response: id 12500345"))

    with caplog.at_level(logging.WARNING):
        assert await MIoTCloudManager(client).refresh_props() is False

    assert "server error (5xx)" not in caplog.text
    assert "dev1|2|1" in client.refresh_props_list


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 404])
async def test_http_error_keeps_the_status_not_the_request(status) -> None:
    """The error message carried the whole request body, every device ID of
    the account for a property refresh, into the warning."""
    response = MagicMock(status=status)
    session = MagicMock()
    session.post = AsyncMock(return_value=response)
    http = MIoTHttpClient(cloud_server="cn", client_id="c",
                          access_token="t", session=session)

    with pytest.raises(MIoTHttpError) as err:
        await http.get_props_async(params=[
            {"did": "243848102", "siid": 2, "piid": 1}])

    assert err.value.status_code == status
    assert "243848102" not in str(err.value)
    assert str(err.value) == (
        f"mihome api post failed, {status}, /app/v2/miotspec/prop/get")
