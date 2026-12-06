"""A central hub gateway that never returns its device list is logged once,
not every minute (XiaoMi/ha_xiaomi_home#1888)."""
# pylint: disable=protected-access
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.xiaomi_home.miot.miot_client import MIoTClient
from custom_components.xiaomi_home.miot.miot_error import MIoTMipsError

LOGGER = "custom_components.xiaomi_home.miot.miot_client"


def _client(mips) -> MIoTClient:
    with patch.object(MIoTClient, "__init__", lambda self, *a, **k: None):
        client = MIoTClient()  # pylint: disable=no-value-for-parameter
    client._uid = "u1"
    client._mips_local = {"g1": mips}
    client._mips_local_state_changed_timers = {}
    client._mips_local_refresh_retry_counts = {}
    client._device_list_gateway = {}
    client._MIoTClient__request_refresh_gw_devices_by_group_id = MagicMock()
    client._MIoTClient__update_devices_from_gw_async = AsyncMock()
    client._MIoTClient__request_show_devices_changed_notify = MagicMock()
    return client


def _records(caplog, level: int) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == LOGGER and r.levelno == level]


@pytest.mark.asyncio
async def test_a_gateway_that_keeps_timing_out_warns_once(caplog) -> None:
    mips = MagicMock(mips_state=True)
    mips.get_dev_list_async = AsyncMock(
        side_effect=MIoTMipsError("request timeout (10000ms)"))
    client = _client(mips)

    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for _ in range(10):
            await client._MIoTClient__refresh_gw_devices_with_group_id_async(
                "g1")
        assert len(_records(caplog, logging.INFO)) == 3
        assert len(_records(caplog, logging.WARNING)) == 1
        # Still retried every time
        assert (client._MIoTClient__request_refresh_gw_devices_by_group_id
                .call_count) == 10
        delays = [c.kwargs["delay"] for c in client.
                  _MIoTClient__request_refresh_gw_devices_by_group_id
                  .call_args_list]
        assert delays[-1] == delays[-2] <= 60

        mips.get_dev_list_async = AsyncMock(return_value={})
        caplog.clear()
        await client._MIoTClient__refresh_gw_devices_with_group_id_async("g1")

    assert any("succeeded again" in m for m in _records(caplog, logging.INFO))
    assert "g1" not in client._mips_local_refresh_retry_counts
    client._MIoTClient__update_devices_from_gw_async.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_first_try_success_logs_nothing_extra(caplog) -> None:
    mips = MagicMock(mips_state=True)
    mips.get_dev_list_async = AsyncMock(return_value={})
    client = _client(mips)

    with caplog.at_level(logging.INFO, logger=LOGGER):
        await client._MIoTClient__refresh_gw_devices_with_group_id_async("g1")

    assert not _records(caplog, logging.INFO)
