"""An unfinished login does not block the next one of the same account."""
# pylint: disable=protected-access
import pytest
import pytest_asyncio
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import AbortFlow

from custom_components.xiaomi_home.config_flow import XiaomiMihomeConfigFlow
from custom_components.xiaomi_home.miot.const import DOMAIN


def _flow(hass: HomeAssistant, flow_id: str, uid: str,
          source: str = config_entries.SOURCE_USER) -> XiaomiMihomeConfigFlow:
    """A flow in progress in Home Assistant's own flow manager."""
    flow = XiaomiMihomeConfigFlow()
    flow.hass, flow.handler, flow.flow_id = hass, DOMAIN, flow_id
    flow.context = {"source": source}
    flow.cur_step = {"type": "form", "step_id": "homes_select"}
    flow._cloud_server, flow._uid = "cn", uid
    hass.config_entries.flow._async_add_flow_progress(flow)
    return flow


def _in_progress(hass: HomeAssistant) -> set[str]:
    return {flow["flow_id"] for flow in hass.config_entries.flow.async_progress(
        include_uninitialized=True)}


@pytest_asyncio.fixture(name="hass")
async def _hass(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    yield hass
    await hass.async_stop(force=True)


@pytest.mark.asyncio
async def test_newer_login_replaces_the_unfinished_one(hass) -> None:
    """Closing the browser tab after the login kept the flow in progress,
    and every later login aborted as already_in_progress."""
    await _flow(hass, "old", "1001")._cc_check_unique_id()
    await _flow(hass, "other", "2002")._cc_check_unique_id()

    new = _flow(hass, "new", "1001")
    await new._cc_check_unique_id()

    assert new.unique_id == "cn1001"
    assert _in_progress(hass) == {"new", "other"}


@pytest.mark.asyncio
async def test_reauth_of_the_account_is_left_alone(hass) -> None:
    reauth = _flow(hass, "reauth", "1001", config_entries.SOURCE_REAUTH)
    reauth.context["unique_id"] = "cn1001"

    await _flow(hass, "new", "1001")._cc_check_unique_id()

    assert _in_progress(hass) == {"new", "reauth"}


@pytest.mark.asyncio
async def test_configured_account_still_aborts(hass, monkeypatch) -> None:
    await _flow(hass, "old", "1001")._cc_check_unique_id()
    new = _flow(hass, "new", "1001")

    def configured() -> None:
        raise AbortFlow("already_configured")
    monkeypatch.setattr(new, "_abort_if_unique_id_configured", configured)

    with pytest.raises(AbortFlow, match="already_configured"):
        await new._cc_check_unique_id()

    assert _in_progress(hass) == {"old", "new"}
