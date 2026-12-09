"""Property refresh through the central hub gateway and LAN control."""
import asyncio
import logging
from typing import TYPE_CHECKING, Optional

from .const import PROP_MSG_POLLED

if TYPE_CHECKING:
    from .miot_client import MIoTClient

_LOGGER = logging.getLogger(__name__)

class MIoTLanManager:
    """Manager for handling MIoT LAN and GW polling and sync logic."""

    def __init__(self, client: 'MIoTClient') -> None:
        self.client = client

    def can_refresh(self, did: str) -> bool:
        """Whether the gateway or LAN refresh can read this device.

        The same routing checks the two readers below use; LAN readiness is
        left out, the refresh cycle waits for it.
        """
        device_gw = self.client.device_list_gateway.get(did, None)
        if device_gw and self.client.mips_local.get(
                device_gw.get('group_id'), None):
            return True
        return self.__lan_reads(did)

    def __lan_reads(self, did: str) -> bool:
        """With a gateway, the LAN reader takes only MIIO devices."""
        if did not in self.client.device_list_lan:
            return False
        return not self.client.mips_local or self.client.is_miio_device(did)

    @staticmethod
    def __prop_ids(params) -> Optional[tuple]:
        """siid and piid of a queue entry; None when it has none."""
        if isinstance(params, dict) and 'siid' in params and 'piid' in params:
            return params['siid'], params['piid']
        return None

    async def refresh_props_from_lan(self) -> bool:
        if not self.client.miot_lan.init_done:
            return False
        request_list = {}
        futures = []
        task_keys = []
        for key in list(self.client.refresh_props_list.keys()):
            did = key.split('|')[0]
            if any(k.startswith(f'{did}|') for k in task_keys):
                continue
            if not self.__lan_reads(did):
                continue
            ids = self.__prop_ids(self.client.refresh_props_list[key])
            if (
                ids and self.client.is_miio_device(did)
                and not self.client.is_miio_lan_prop(did, *ids)
            ):
                # Not in the MIIO table or LAN down: gateway or cloud reads it
                continue
            params = self.client.refresh_props_list.pop(key)
            if not isinstance(params, dict) or not all(
                    key in params for key in ('did', 'siid', 'piid')):
                continue
            clean_param = {
                'did': params['did'],
                'siid': params['siid'],
                'piid': params['piid'],
            }
            request_list[key] = clean_param
            task_keys.append(key)
            futures.append(self.client.miot_lan.get_prop_async(
                did=did, siid=params['siid'], piid=params['piid'],
                timeout_ms=6000))

        if not futures:
            return False

        results = await asyncio.gather(*futures, return_exceptions=True)
        succeed_once = False
        failed_requests = {}
        for key, result in zip(task_keys, results):
            if result is None or isinstance(result, Exception):
                failed_requests[key] = request_list[key]
                continue
            param = request_list[key]
            self.client.on_prop_msg(
                params={
                    'did': param['did'],
                    'siid': param['siid'],
                    'piid': param['piid'],
                    'value': result,
                    PROP_MSG_POLLED: True},
                ctx=None)
            succeed_once = True
            self.client.refresh_prop_done(key)

        if failed_requests:
            _LOGGER.debug(
                'refresh props failed, lan, %s', list(failed_requests.keys()))
            for key, params in failed_requests.items():
                self.client.refresh_prop_failed(key, params)

        return succeed_once

    async def refresh_props_from_gw(self) -> bool:
        if not self.client.mips_local or not self.client.device_list_gateway:
            return False
        request_list = {}
        futures = []
        task_keys = []
        for key in list(self.client.refresh_props_list.keys()):
            did = key.split('|')[0]
            if any(k.startswith(f'{did}|') for k in task_keys):
                continue
            device_gw = self.client.device_list_gateway.get(did, None)
            if not device_gw or self.client.prefers_lan(did):
                continue
            mips_gw = self.client.mips_local.get(device_gw['group_id'], None)
            if not mips_gw:
                _LOGGER.error('mips gateway not exist, %s', key)
                continue
            ids = self.__prop_ids(self.client.refresh_props_list[key])
            if ids and (
                self.client.is_miio_lan_first(did, *ids)
                or (key in self.client.refresh_props_cloud_missed
                    and self.client.is_miio_lan_prop(did, *ids))
            ):
                # Local polling or a cloud miss: the gateway yields to the LAN
                continue
            params = self.client.refresh_props_list.pop(key)
            if not isinstance(params, dict) or not all(
                    key in params for key in ('did', 'siid', 'piid')):
                continue
            clean_param = {
                'did': params['did'],
                'siid': params['siid'],
                'piid': params['piid'],
            }
            request_list[key] = clean_param
            task_keys.append(key)
            futures.append(mips_gw.get_prop_async(
                did=did, siid=params['siid'], piid=params['piid'],
                timeout_ms=6000))

        if not futures:
            return False

        results = await asyncio.gather(*futures, return_exceptions=True)
        succeed_once = False
        failed_requests = {}
        for key, result in zip(task_keys, results):
            if result is None or isinstance(result, Exception):
                failed_requests[key] = request_list[key]
                continue
            param = request_list[key]
            self.client.on_prop_msg(
                params={
                    'did': param['did'],
                    'siid': param['siid'],
                    'piid': param['piid'],
                    'value': result,
                    PROP_MSG_POLLED: True},
                ctx=None)
            succeed_once = True
            self.client.refresh_prop_done(key)

        if failed_requests:
            _LOGGER.debug(
                'refresh props failed, gw, %s', list(failed_requests.keys()))
            for key, params in failed_requests.items():
                self.client.refresh_prop_failed(key, params)

        return succeed_once
