"""Chosen non-standard functions of a model are created even while
"Hide non-standard created entities" is on.

The fish tank xiaomi.fishbowl.m200 has its feeder and water temperature
alert only in vendor (xiaomi-spec) services, so hiding non-standard
entities hid them.
"""
# pylint: disable=protected-access
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.xiaomi_home import _hides_non_standard
from custom_components.xiaomi_home.miot.miot_i18n import _MIoTSpecMultiLang
from custom_components.xiaomi_home.miot.miot_spec import MIoTSpecParser

MODEL = "xiaomi.fishbowl.m200"
URN = "urn:miot-spec-v2:device:fish-tank:0000A0A2:xiaomi-m200:2"
VENDOR = "urn:xiaomi-spec"


def _item(siid: int, iid: int, proprietary: bool = True):
    return SimpleNamespace(
        proprietary=proprietary, iid=iid, service=SimpleNamespace(iid=siid))


def test_listed_items_of_the_model_are_kept() -> None:
    assert not _hides_non_standard(MODEL, "property", _item(5, 1))
    assert not _hides_non_standard(MODEL, "property", _item(13, 3))
    assert not _hides_non_standard(MODEL, "event", _item(5, 1))
    assert not _hides_non_standard(MODEL, "event", _item(13, 1))


def test_other_non_standard_items_stay_hidden() -> None:
    # Not listed: light editing, exception card, bind time
    assert _hides_non_standard(MODEL, "property", _item(4, 1))
    assert _hides_non_standard(MODEL, "property", _item(12, 1))
    assert _hides_non_standard(MODEL, "property", _item(14, 1))
    # An action with the same numbers as a listed event
    assert _hides_non_standard(MODEL, "action", _item(5, 1))
    # The same codes on another model
    assert _hides_non_standard("zhimi.fan.za5", "property", _item(5, 1))


def test_standard_items_are_never_hidden() -> None:
    assert not _hides_non_standard(
        "zhimi.fan.za5", "property", _item(2, 1, proprietary=False))


def _prop(piid, name, fmt, access, **extra):
    return {"iid": piid, "type": f"{VENDOR}:property:{name}:0000:xiaomi-m200:1",
            "description": "", "format": fmt, "access": access, **extra}


SPEC = {
    "type": URN, "description": "Fish Tank",
    "services": [
        {"iid": 5, "type": f"{VENDOR}:service:feeder:00007802:xiaomi-m200:1",
         "description": "feeder",
         "properties": [
             _prop(1, "feeder-status", "uint8", ["read", "notify"],
                   **{"value-list": [{"value": 0, "description": "Idle"},
                                     {"value": 1, "description": "Busy"}]}),
             _prop(2, "today-feeded-num", "uint8", ["read", "notify"],
                   **{"value-range": [0, 255, 1]}),
         ],
         "events": [{"iid": 1, "type": f"{VENDOR}:event:feed-result:0:x:1",
                     "description": "", "arguments": [2]}]},
        {"iid": 13, "type": f"{VENDOR}:service:temp-custom:00007805:m200:1",
         "description": "temp-custom",
         "properties": [
             _prop(3, "temp-warn-min", "uint8",
                   ["read", "notify", "write"],
                   **{"value-range": [0, 40, 1]}),
         ]},
    ],
}


class _Storage:
    def __init__(self) -> None:
        self.files: dict = {("miot_specs", "spec_std_lib"): {
            "data": {}, "ts": int(time.time())}}

    async def load_async(self, domain, name, type_=None):
        del type_
        return self.files.get((domain, name))

    async def save_async(self, domain, name, data):
        self.files[(domain, name)] = data
        return True


@pytest.mark.asyncio
async def test_the_shown_items_get_names_and_units() -> None:
    parser = MIoTSpecParser(lang="en", storage=_Storage())
    with patch.object(parser._std_lib, "load"):
        await parser.init_async()
    parser._MIoTSpecParser__get_instance = AsyncMock(return_value=SPEC)
    with patch.object(_MIoTSpecMultiLang,
                      "_MIoTSpecMultiLang__get_multi_lang_async",
                      AsyncMock(return_value={})):
        instance = await parser.parse(URN)

    services = {s.iid: s for s in instance.services}
    feeder, alert = services[5], services[13]
    assert feeder.proprietary
    assert feeder.description_trans == "Feeder"
    props = {p.iid: p for p in feeder.properties}
    assert props[1].description_trans == "Status"
    assert props[2].description_trans == "Feedings Today"
    assert feeder.events[0].description_trans == "Result"
    assert alert.description_trans == "Water Temperature Alert"
    assert alert.properties[0].description_trans == "Minimum"
    assert alert.properties[0].unit == "celsius"
