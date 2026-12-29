"""Home Assistant's reauthentication flow for a rejected Xiaomi login."""
# pylint: disable=protected-access
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.components import webhook
from homeassistant.data_entry_flow import AbortFlow

from custom_components.xiaomi_home import config_flow
from custom_components.xiaomi_home.config_flow import XiaomiMihomeConfigFlow
from custom_components.xiaomi_home.miot.const import DOMAIN
from custom_components.xiaomi_home.oauth import async_start_login
from custom_components.xiaomi_home.options_flow import OptionsFlowHandler

ENTRY_DATA = {
    "virtual_did": "4242", "storage_path": "/tmp/xh", "cloud_server": "cn",
    "uuid": "u" * 32, "uid": "1001", "nick_name": "Raphael",
    "oauth_redirect_url": "http://homeassistant.local:8123/api/webhook/4242",
    "integration_language": "en"}


def _flow() -> XiaomiMihomeConfigFlow:
    flow = XiaomiMihomeConfigFlow()
    flow.hass = MagicMock()
    flow.hass.data = {DOMAIN: {"miot_storage": MagicMock()}}
    flow.context = {"source": config_entries.SOURCE_REAUTH,
                    "entry_id": "entry1"}
    return flow


@pytest.mark.asyncio
async def test_reauth_loads_the_entry_and_asks_to_log_in() -> None:
    flow = _flow()
    with patch.object(config_flow, "MIoTI18n") as i18n:
        i18n.return_value.init_async = AsyncMock()
        result = await flow.async_step_reauth(ENTRY_DATA)

    assert result["type"] == "form"
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"]["nick_name"] == "Raphael"
    assert flow._virtual_did == "4242"
    assert flow._oauth_redirect_url_full == ENTRY_DATA["oauth_redirect_url"]
    assert flow._uuid == "u" * 32


def _logged_in_flow(uid: str) -> XiaomiMihomeConfigFlow:
    flow = _flow()
    flow._cloud_server, flow._uid, flow._virtual_did = "cn", "1001", "4242"
    flow._auth_info = {"access_token": "a", "refresh_token": "r"}
    flow._miot_storage = MagicMock()
    flow._miot_storage.update_user_config_async = AsyncMock(return_value=True)
    flow._miot_http = MagicMock()
    flow._miot_http.get_uid_async = AsyncMock(return_value=uid)
    flow._miot_http.deinit_async = AsyncMock()
    flow._cc_get_mihome_cert = AsyncMock()
    entry = SimpleNamespace(unique_id="cn1001", entry_id="entry1")
    flow._get_reauth_entry = MagicMock(return_value=entry)
    flow.hass.config_entries.async_entry_for_domain_unique_id = MagicMock(
        return_value=None)
    return flow


@pytest.mark.asyncio
async def test_reauth_with_another_account_stores_nothing() -> None:
    flow = _logged_in_flow(uid="2002")
    with pytest.raises(AbortFlow) as aborted:
        await flow._XiaomiMihomeConfigFlow__finish_reauth_login_async()

    assert aborted.value.reason == "reauth_account_mismatch"
    flow._miot_storage.update_user_config_async.assert_not_awaited()


@pytest.mark.asyncio
async def test_reauth_with_the_same_account_stores_the_login() -> None:
    flow = _logged_in_flow(uid="1001")
    flow._cc_fut_oauth_code = async_start_login(
        flow.hass, "4242", "state", None)
    flow._cc_fut_oauth_code.set_result("code")
    await flow._XiaomiMihomeConfigFlow__finish_reauth_login_async()

    flow._miot_storage.update_user_config_async.assert_awaited_once_with(
        uid="1001", cloud_server="cn", config={"auth_info": flow._auth_info})
    assert "4242" not in flow.hass.data[webhook.DOMAIN]
    assert flow._miot_http is None


@pytest.mark.asyncio
@pytest.mark.parametrize("login_open", [False, True])
@pytest.mark.parametrize("options_login", [False, True])
async def test_the_configure_dialog_does_not_break_a_pending_reauth(
        login_open, options_login) -> None:
    """Closing the CONFIGURE dialog removed the webhook and the data of the
    login that Home Assistant asked for: the login failed from then on, or
    its page led nowhere."""
    flow = _flow()
    flow.hass.async_create_background_task = (
        lambda coro, name: asyncio.get_running_loop().create_task(coro))
    entry = MagicMock(data={**ENTRY_DATA, "home_selected": {}}, options={})
    options = OptionsFlowHandler(entry)
    options.hass = flow.hass
    received = []

    async def check_oauth() -> None:
        received.append(await flow._cc_get_oauth_code())

    with patch.object(config_flow, "MIoTI18n") as i18n, \
            patch.object(config_flow, "async_get_clientsession"), \
            patch.object(config_flow, "MIoTOauthClient") as oauth, \
            patch.object(flow, "_XiaomiMihomeConfigFlow__check_oauth_async",
                         check_oauth):
        i18n.return_value.init_async = AsyncMock()
        oauth.return_value = MagicMock(state="state")
        await flow.async_step_reauth(ENTRY_DATA)
        if login_open:
            await flow.async_step_oauth()
        if options_login:
            options._cc_fut_oauth_code = async_start_login(
                options.hass, "4242", "state", None)
        options.async_remove()
        result = await flow.async_step_oauth()

    assert result["type"] == "progress"
    await flow.hass.data[webhook.DOMAIN]["4242"].handler(
        flow.hass, "4242", SimpleNamespace(
            query={"code": "the-code", "state": "state"}))
    await flow._cc_task_oauth
    assert received == ["the-code"]


def test_reauth_strings_exist() -> None:
    import json  # pylint: disable=import-outside-toplevel
    from pathlib import Path  # pylint: disable=import-outside-toplevel
    strings = json.loads((Path(config_flow.__file__).parent
                          / "translations/en.json").read_text())
    assert "reauth_confirm" in strings["config"]["step"]
    assert "reauth_account_mismatch" in strings["config"]["abort"]


class _StopSetup(Exception):
    """Ends async_setup_entry right after the client is created."""


async def _setup_until_client(auth_rejected: bool):
    import custom_components.xiaomi_home as xiaomi_home  # pylint: disable=import-outside-toplevel
    miot_client = MagicMock()
    miot_client.auth_rejected = auth_rejected
    miot_client.deinit_async = AsyncMock()
    hass = MagicMock()
    hass.data = {DOMAIN: {"miot_clients": {"entry1": miot_client}}}
    entry = MagicMock()
    entry.entry_id = "entry1"
    entry.data = dict(ENTRY_DATA)
    with patch.object(xiaomi_home, "get_miot_instance_async",
                      AsyncMock(return_value=miot_client)), \
            patch.object(xiaomi_home, "persistent_notification"), \
            patch.object(xiaomi_home, "MIoTSpecParser",
                         side_effect=_StopSetup):
        with pytest.raises(_StopSetup):
            await xiaomi_home.async_setup_entry(hass, entry)
    return hass, entry, miot_client


@pytest.mark.asyncio
async def test_setup_starts_reauth_when_the_login_was_rejected() -> None:
    """The token refresh during client creation can already be rejected."""
    hass, entry, _ = await _setup_until_client(auth_rejected=True)
    entry.async_start_reauth.assert_called_once_with(hass)


@pytest.mark.asyncio
async def test_a_later_rejection_starts_reauth() -> None:
    hass, entry, miot_client = await _setup_until_client(auth_rejected=False)
    entry.async_start_reauth.assert_not_called()

    miot_client.on_auth_rejected()  # the client calls it on a later refresh
    entry.async_start_reauth.assert_called_once_with(hass)
