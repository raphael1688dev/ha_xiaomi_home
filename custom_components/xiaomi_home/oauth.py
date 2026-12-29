# -*- coding: utf-8 -*-
"""
The OAuth webhook that the config flow and the options flow share.
"""
import asyncio
import traceback
from typing import Optional

from aiohttp import web
from aiohttp.hdrs import METH_GET
import logging

from homeassistant.components.webhook import (
    async_register as webhook_async_register,
    async_unregister as webhook_async_unregister
)
from homeassistant.core import HomeAssistant, callback

from .miot.const import (
    DOMAIN
)
from .miot.web_pages import oauth_redirect_page
from .miot.miot_error import (
    MIoTConfigError, MIoTErrorCode)
from .miot.miot_i18n import MIoTI18n

_LOGGER = logging.getLogger(__name__)


@callback
def async_start_login(
    hass: HomeAssistant, webhook_id: str, state: str, i18n: MIoTI18n
) -> asyncio.Future[str]:
    """Return a future for the code that the login page sends.

    An entry has one webhook and one state, but two of its flows can wait for
    a login: the reauthentication that Home Assistant starts, whose dialog
    can be closed and opened again, and the CONFIGURE dialog.
    """
    login_data: dict = hass.data.setdefault(DOMAIN, {}).setdefault(
        webhook_id, {})
    login_data['oauth_state'] = state
    login_data['i18n'] = i18n
    fut_oauth_code: asyncio.Future[str] = (
        asyncio.get_running_loop().create_future())
    login_data['logins'] = [
        *_get_waiting_logins(login_data), fut_oauth_code]
    webhook_async_unregister(hass, webhook_id=webhook_id)
    webhook_async_register(
        hass,
        domain=DOMAIN,
        name='oauth redirect url webhook',
        webhook_id=webhook_id,
        handler=_handle_oauth_webhook,
        allowed_methods=(METH_GET,),
    )
    return fut_oauth_code


@callback
def async_end_login(
    hass: HomeAssistant, webhook_id: str,
    fut_oauth_code: Optional[asyncio.Future[str]]
) -> None:
    """Forget a login, and the webhook unless another flow waits for it."""
    if fut_oauth_code is not None and not fut_oauth_code.done():
        fut_oauth_code.cancel()
    login_data: Optional[dict] = hass.data.get(DOMAIN, {}).get(webhook_id)
    if login_data is None or _get_waiting_logins(login_data):
        return
    webhook_async_unregister(hass, webhook_id=webhook_id)
    del hass.data[DOMAIN][webhook_id]


def _get_waiting_logins(login_data: dict) -> list[asyncio.Future[str]]:
    return [fut for fut in login_data.get('logins', []) if not fut.done()]


async def _handle_oauth_webhook(hass, webhook_id, request):
    """Webhook to handle oauth2 callback."""
    # pylint: disable=inconsistent-quotes
    login_data: dict = hass.data[DOMAIN][webhook_id]
    i18n: MIoTI18n = login_data.get('i18n', None)
    try:
        data = dict(request.query)
        if data.get('code', None) is None or data.get('state', None) is None:
            raise MIoTConfigError(
                'invalid oauth code or state',
                MIoTErrorCode.CODE_CONFIG_INVALID_INPUT)

        logins = _get_waiting_logins(login_data)
        if not logins or data['state'] != login_data['oauth_state']:
            raise MIoTConfigError(
                'inconsistent OAuth state',
                MIoTErrorCode.CODE_CONFIG_INVALID_STATE)

        # A code is valid once. The flow that started last is the one the
        # user has open
        logins[-1].set_result(data['code'])
        _LOGGER.info('webhook received the OAuth code')

        success_trans: dict = {}
        if i18n:
            trans = i18n.translate('oauth2.success')
            if isinstance(trans, dict):
                success_trans = trans
        return web.Response(
            body=await oauth_redirect_page(
                title=success_trans.get('title', 'Success'),
                content=success_trans.get(
                    'content', (
                        'Please close this page and return to the account '
                        'authentication page to click NEXT')),
                button=success_trans.get('button', 'Close Page'),
                success=True,
            ), content_type='text/html')

    except Exception as err:  # pylint: disable=broad-exception-caught
        _LOGGER.error("oauth webhook error: %s", traceback.format_exc())
        fail_trans: dict = {}
        err_msg: str = str(err)
        if i18n:
            if isinstance(err, MIoTConfigError):
                err_msg = i18n.translate_str(
                    f'oauth2.error_msg.{err.code.value}'
                ) or err.message
            trans = i18n.translate('oauth2.fail')
            if isinstance(trans, dict):
                fail_trans = trans
        return web.Response(
            body=await oauth_redirect_page(
                title=fail_trans.get('title', 'Authentication Failed'),
                content=str(fail_trans.get('content', (
                    '{error_msg}, Please close this page and return to the '
                    'account authentication page to click the authentication '
                    'link again.'))).replace('{error_msg}', err_msg),
                button=fail_trans.get('button', 'Close Page'),
                success=False),
            content_type='text/html')
