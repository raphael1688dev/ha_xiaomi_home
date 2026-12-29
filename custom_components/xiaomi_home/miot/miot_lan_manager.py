"""Property refresh through the central hub gateway and LAN control."""
import asyncio
import logging
from typing import TYPE_CHECKING, Any, Callable, Coroutine

from .const import PROP_MSG_POLLED

if TYPE_CHECKING:
    from .miot_client import MIoTClient

_LOGGER = logging.getLogger(__name__)

class MIoTLanManager:
    """Manager for handling MIoT LAN and GW polling and sync logic."""

    def __init__(self, client: 'MIoTClient') -> None:
        self.client = client

    async def refresh_props_from_lan(self) -> bool:
        return await self.__refresh_props(
            'lan', self.client.miot_lan.get_prop_async)

    async def refresh_props_from_gw(self) -> bool:
        return await self.__refresh_props('gateway', self.__get_prop_from_gw)

    async def __get_prop_from_gw(self, did: str, **kwargs: Any) -> Any:
        group_id: str = self.client.device_list_gateway[did]['group_id']
        return await self.client.mips_local[group_id].get_prop_async(
            did=did, **kwargs)

    async def __refresh_props(
        self, source: str, read: Callable[..., Coroutine[Any, Any, Any]]
    ) -> bool:
        """Read the first queued property of every device whose turn it is at
        this source. Return whether any of them was read."""
        requests: dict[str, dict] = {}
        dids: set[str] = set()
        for key in list(self.client.refresh_props_list):
            did = key.split('|', 1)[0]
            # One property per device: several at a time can upset a device
            if did in dids or self.client.refresh_prop_source(key) != source:
                continue
            dids.add(did)
            requests[key] = self.client.refresh_props_list.pop(key)
        if not requests:
            return False

        results = await asyncio.gather(
            *(read(did=params['did'], siid=params['siid'],
                   piid=params['piid'], timeout_ms=6000)
              for params in requests.values()),
            return_exceptions=True)
        failed: list[str] = []
        for (key, params), result in zip(requests.items(), results):
            if result is None or isinstance(result, BaseException):
                failed.append(key)
                self.client.refresh_prop_failed(key, params, source)
                continue
            self.client.on_prop_msg(
                params={
                    'did': params['did'],
                    'siid': params['siid'],
                    'piid': params['piid'],
                    'value': result,
                    PROP_MSG_POLLED: True},
                ctx=None)
            self.client.refresh_prop_done(key)
        if failed:
            _LOGGER.debug('refresh props failed, %s, %s', source, failed)
        return len(failed) < len(requests)
