"""Batched property refresh through the Xiaomi cloud."""
import asyncio
import logging
import traceback
from itertools import islice
from typing import TYPE_CHECKING, Optional

import aiohttp

from .const import CLOUD_PROPS_DEVICE_LIMITS, PROP_MSG_POLLED
from .miot_error import MIoTClientError, MIoTErrorCode, MIoTHttpError

if TYPE_CHECKING:
    from .miot_client import MIoTClient

_LOGGER = logging.getLogger(__name__)

class MIoTCloudManager:
    """Manager for handling MIoT cloud polling and sync logic."""

    def __init__(self, client: 'MIoTClient') -> None:
        self.client = client
        # Properties per device in the request being put together
        self.__device_counts: dict[str, int] = {}

    async def refresh_props(self, patch_len: int = 150) -> bool:
        if not self.client.miot_network.network_status:
            return False

        if not self.client.refresh_props_list:
            return False

        # Properties the cloud did not return before wait for the gateway
        # or LAN instead of being asked for again
        missed = self.client.refresh_props_cloud_missed
        self.__device_counts = {}
        request_items = dict(islice(
            ((key, val) for key, val in self.client.refresh_props_list.items()
             if key not in missed and self.__within_device_limit(val)),
            patch_len))
        for k in request_items:
            del self.client.refresh_props_list[k]

        clean_request_list = {}
        clean_params = []
        for key, val in request_items.items():
            if isinstance(
                    val,
                    dict) and 'did' in val and 'siid' in val and 'piid' in val:
                clean_item = {
                    'did': str(val['did']),
                    'siid': int(val['siid']),
                    'piid': int(val['piid']),
                }
                clean_request_list[key] = clean_item
                clean_params.append(clean_item)

        if not clean_params:
            return False

        try:
            results = await self.client.miot_http.get_props_async(
                params=clean_params)
            if not results:
                raise MIoTClientError('get_props_async failed')
            delivered = False
            for result in results:
                if (
                    not isinstance(result, dict)
                    or 'did' not in result
                    or 'siid' not in result
                    or 'piid' not in result
                    or 'value' not in result
                ):
                    continue
                did, siid, piid = (
                    result['did'], result['siid'], result['piid'])
                key = f'{did}|{siid}|{piid}'
                if key not in clean_request_list:
                    continue
                if (result.get('code', 0) != 0 or result['value'] is None) and (
                        self.__device_limit(result) is not None):
                    # The value that comes with an error is not the
                    # device's; ask again
                    continue
                del clean_request_list[key]
                self.client.on_prop_msg(
                    params={**result, PROP_MSG_POLLED: True}, ctx=None)
                self.client.refresh_prop_done(key)
                delivered = True
            if clean_request_list:
                # Not returned or returned with an error code: left to the
                # gateway or LAN when they can read the device. A model with
                # a request limit fails now and then even within it; the
                # cloud asks for its properties again, up to the attempt
                # limit, instead of dropping them after one miss.
                _LOGGER.debug(
                    'refresh props failed, cloud, %s',
                    list(clean_request_list.keys()))
                for key, params in clean_request_list.items():
                    self.client.refresh_prop_failed(
                        key, params,
                        cloud_miss=self.__device_limit(params) is None)
            return delivered
        except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError) as err:
            err_msg = f'{type(err).__name__}: {err}' if str(err) else type(
                err).__name__
            _LOGGER.warning(
                'refresh props failed, cloud network/timeout: %s', err_msg)
            self.__requeue(clean_request_list)
            return False
        # MIoTHttpError is not a MIoTClientError: without it here, a 401 or
        # 5xx from the cloud fell through to the generic ERROR with a trace
        except (MIoTClientError, MIoTHttpError) as err:
            err_str = str(err).lower()
            err_code = getattr(err, 'code', None)
            if (err_code == MIoTErrorCode.CODE_HTTP_INVALID_ACCESS_TOKEN
                    or 'unauthorized(401)' in err_str):
                _LOGGER.warning(
                    'refresh props failed, cloud: unauthorized(401). Access '
                    'token is likely invalid or expired. Please '
                    're-authenticate.'
                )
            elif 500 <= (getattr(err, 'status_code', None) or 0) < 600:
                # Judged by the status, not by digits in the message
                _LOGGER.warning(
                    'refresh props failed, cloud: server error (5xx). Xiaomi '
                    'cloud might be temporarily down or unstable. Details: %s',
                    err)
            else:
                _LOGGER.error(
                    'refresh props error, cloud, %s, %s',
                    err, traceback.format_exc())
            # Add failed request back to the list
            self.__requeue(clean_request_list)
            return False
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOGGER.error(
                'refresh props error, cloud, %s, %s',
                err, traceback.format_exc())
            self.__requeue(clean_request_list)
            return False

    def __device_limit(self, params: dict) -> Optional[int]:
        device = self.client.device_list.get(params.get('did'), None) or {}
        return CLOUD_PROPS_DEVICE_LIMITS.get(device.get('model', None), None)

    def __within_device_limit(self, params: dict) -> bool:
        """Count a queued property towards its device's request limit.

        Called once per candidate while a request is put together; a
        property over the limit stays queued for the next request.
        """
        if not isinstance(params, dict):
            return True
        limit = self.__device_limit(params)
        if limit is None:
            return True
        did = params.get('did')
        count = self.__device_counts.get(did, 0)
        if count >= limit:
            return False
        self.__device_counts[did] = count + 1
        return True

    def __requeue(self, request_list: dict) -> None:
        """The cloud request failed as a whole: queue the properties again.

        This does not use up their attempts. The gateway or LAN may still
        read them, one property per device per cycle, and while nothing can
        read them the refresh gives up after three idle cycles.
        """
        self.client.refresh_props_list.update(request_list)
