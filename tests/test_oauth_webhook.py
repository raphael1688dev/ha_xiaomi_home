"""The OAuth callback webhook keeps the code and state out of the log and
the result page (from XiaoMi/ha_xiaomi_home#1873)."""
import logging
from types import SimpleNamespace

import pytest
from homeassistant.components import webhook

from custom_components.xiaomi_home.miot.const import DOMAIN
from custom_components.xiaomi_home.oauth import (
    _handle_oauth_webhook, async_end_login, async_start_login)

WEBHOOK_ID = "hook"
EXPECTED_STATE = "expected-state-0123456789"


def _hass():
    hass = SimpleNamespace(data={})
    return hass, async_start_login(hass, WEBHOOK_ID, EXPECTED_STATE, None)


def _request(**query):
    return SimpleNamespace(query=query)


@pytest.mark.asyncio
async def test_state_mismatch_reveals_neither_state(caplog) -> None:
    """The error named both states. It is logged with its traceback at
    ERROR, and shown on the page when there is no translation. The expected
    state stays valid after a mismatch."""
    hass, future = _hass()
    with caplog.at_level(logging.DEBUG):
        response = await _handle_oauth_webhook(
            hass, WEBHOOK_ID,
            _request(code="the-code", state="<b>attacker-state</b>"))

    page = response.text
    for value in (EXPECTED_STATE, "attacker-state", "the-code"):
        assert value not in caplog.text
        assert value not in page
    assert not future.done()
    # Still waiting for the real callback
    assert hass.data[DOMAIN][WEBHOOK_ID]["oauth_state"] == EXPECTED_STATE


@pytest.mark.asyncio
async def test_valid_callback_delivers_the_code_without_logging_it(
        caplog) -> None:
    hass, future = _hass()
    with caplog.at_level(logging.DEBUG):
        await _handle_oauth_webhook(
            hass, WEBHOOK_ID, _request(code="the-code", state=EXPECTED_STATE))

    assert future.result() == "the-code"
    assert "the-code" not in caplog.text
    assert EXPECTED_STATE not in caplog.text
    # A reload of the result page delivers nothing
    page = (await _handle_oauth_webhook(
        hass, WEBHOOK_ID, _request(code="2nd", state=EXPECTED_STATE))).text
    assert "inconsistent OAuth state" in page


@pytest.mark.asyncio
async def test_missing_code_does_not_complete_the_flow() -> None:
    hass, future = _hass()
    await _handle_oauth_webhook(
        hass, WEBHOOK_ID, _request(state=EXPECTED_STATE))
    assert not future.done()


def _registered(hass) -> bool:
    return WEBHOOK_ID in hass.data[webhook.DOMAIN]


@pytest.mark.asyncio
async def test_two_flows_of_an_entry_wait_for_a_login() -> None:
    """The code goes to the login that was started last, which is the open
    dialog. When that is closed, the other one can still be finished."""
    hass, reauth = _hass()
    options = async_start_login(hass, WEBHOOK_ID, EXPECTED_STATE, None)
    await _handle_oauth_webhook(
        hass, WEBHOOK_ID, _request(code="1st", state=EXPECTED_STATE))
    assert options.result() == "1st"
    assert not reauth.done()

    async_end_login(hass, WEBHOOK_ID, options)
    assert _registered(hass)
    await _handle_oauth_webhook(
        hass, WEBHOOK_ID, _request(code="2nd", state=EXPECTED_STATE))
    assert reauth.result() == "2nd"

    async_end_login(hass, WEBHOOK_ID, reauth)
    assert not _registered(hass)
    assert WEBHOOK_ID not in hass.data[DOMAIN]


@pytest.mark.asyncio
async def test_a_retried_login_leaves_nothing_behind() -> None:
    hass, failed = _hass()
    failed.set_result("a code that the cloud refuses")
    retry = async_start_login(hass, WEBHOOK_ID, EXPECTED_STATE, None)
    async_end_login(hass, WEBHOOK_ID, retry)

    assert retry.cancelled()
    assert not _registered(hass)
    assert WEBHOOK_ID not in hass.data[DOMAIN]
