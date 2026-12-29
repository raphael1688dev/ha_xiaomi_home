"""What a start removes from the entity registry.

These run the real setup of the entry and of every platform on Home
Assistant's own entity registry. The setup used to remove by unique ID alone.
A boolean property has the same unique ID as a binary sensor and as text, and
so has an action as notify and as text entity, so every start removed the
entities in use and created them again. Home Assistant deletes the helpers
(statistics, history stats) of an entity that is removed.
"""
# pylint: disable=protected-access
import importlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

import custom_components.xiaomi_home as xiaomi_home
from custom_components.xiaomi_home.miot.const import (
    DOMAIN, SUPPORTED_PLATFORMS)
from custom_components.xiaomi_home.miot.miot_spec import MIoTSpecInstance

from .test_official_migration import (  # pylint: disable=unused-import
    _registry_fixture)

_MODEL = "xiaomi-iv2001:1"
_CONTACT = "contact-state"  # a boolean, shown as binary sensor or as text
_PLAY = "play-text"  # an action with an argument
_FEED = "pet-food-out"  # an action with an argument that also has a button


def _spec_part(iid: int, kind: str, name: str, **fields) -> dict:
    return {
        "iid": iid, "type": f"urn:miot-spec-v2:{kind}:{name}:00000001:{_MODEL}",
        "name": name, "description": name, "description_trans": name, **fields}


def _spec(filtered: tuple[str, ...] = ()) -> MIoTSpecInstance:
    def part(iid: int, kind: str, name: str, **fields) -> dict:
        return _spec_part(
            iid, kind, name, need_filter=name in filtered, **fields)

    return MIoTSpecInstance.load({
        "urn": f"urn:miot-spec-v2:device:feeder:0000A06E:{_MODEL}",
        "name": "feeder", "description": "Feeder",
        "description_trans": "Feeder",
        "services": [_spec_part(
            2, "service", "pet-feeder",
            properties=[
                part(1, "property", _CONTACT, format="bool",
                     access=["read", "notify"], unit=None, value_range=None,
                     value_list=[
                         {"name": "open", "value": True,
                          "description": "Open"},
                         {"name": "close", "value": False,
                          "description": "Close"}]),
                part(7, "property", "measure", format="uint8",
                     access=["write"], unit=None, value_range=[1, 30, 1],
                     value_list=None)],
            events=[],
            actions=[part(1, "action", _FEED, **{"in": [7], "out": []}),
                     part(2, "action", _PLAY, **{"in": [7], "out": []})])],
    })


class _Home:
    """One entry with one device, started as often as a test needs."""

    def __init__(self, registry) -> None:
        self.hass, self.reg, self.entry = (
            registry.hass, registry.reg, registry.entry)
        self.hass.data[DOMAIN] = {"miot_clients": {}}
        self.hass.config_entries.async_update_entry(self.entry, data={
            "uid": "u", "cloud_server": "cn", "integration_language": "en"})
        self.hass.config_entries.async_forward_entry_setups = self._platforms
        self.removed: list[str] = []
        self.hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_updated)

    @callback
    def _registry_updated(self, event) -> None:
        if event.data["action"] == "remove":
            self.removed.append(event.data["entity_id"])

    async def _platforms(self, entry, platforms) -> None:
        assert platforms == SUPPORTED_PLATFORMS
        for platform in platforms:
            def add(entities, *_, domain=platform) -> None:
                for entity in entities:
                    self.reg.async_get_or_create(
                        domain, DOMAIN, entity.unique_id, config_entry=entry,
                        suggested_object_id=entity.entity_id.split(".", 1)[1])

            module = importlib.import_module(
                f"custom_components.xiaomi_home.{platform}")
            await module.async_setup_entry(self.hass, entry, add)

    async def start(self, *display: str, debug: bool = False,
                    filtered: tuple[str, ...] = ()) -> list[str]:
        """Start with these options; return the entities it removed."""
        client = MagicMock()
        client.device_list = {"123": {
            "did": "123", "name": "Feeder", "urn": "urn",
            "model": "xiaomi.feeder.iv2001"}}
        client.area_name_rule = "none"
        client.cloud_server = "cn"
        client.auth_rejected = False
        client.hide_non_standard_entities = False
        client.action_debug = debug
        client.display_binary_bool = "bool" in display
        client.display_binary_text = "text" in display
        client.miot_storage.load_user_config_async = AsyncMock(
            return_value={})
        parser = MagicMock(init_async=AsyncMock(), deinit_async=AsyncMock())
        parser.parse = AsyncMock(return_value=_spec(filtered))
        manufacturer = MagicMock(
            init_async=AsyncMock(), deinit_async=AsyncMock())
        manufacturer.get_name.return_value = "Xiaomi"
        self.removed.clear()
        with patch.object(xiaomi_home, "get_miot_instance_async",
                          AsyncMock(return_value=client)), \
                patch.object(xiaomi_home, "MIoTSpecParser",
                             return_value=parser), \
                patch.object(xiaomi_home, "DeviceManufacturer",
                             return_value=manufacturer), \
                patch.object(xiaomi_home.persistent_notification,
                             "async_dismiss"):
            await xiaomi_home.async_setup_entry(self.hass, self.entry)
        await self.hass.async_block_till_done()
        return list(self.removed)

    def domains(self, name: str) -> list[str]:
        """The domains in which a property or action is registered."""
        part = "_" + name.replace("-", "_") + "_"
        return sorted(
            entry.domain for entry in self.reg.entities.values()
            if part in entry.unique_id)


@pytest.fixture(name="home")
def _home_fixture(registry) -> _Home:
    return _Home(registry)


@pytest.mark.asyncio
@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("display,domains", [
    (("bool",), ["binary_sensor"]),
    (("text",), ["sensor"]),
    (("bool", "text"), ["binary_sensor", "sensor"]),
])
async def test_a_restart_removes_nothing(
        home, display, domains, debug) -> None:
    await home.start(*display, debug=debug)
    entity_ids = set(home.reg.entities)

    assert await home.start(*display, debug=debug) == []

    assert set(home.reg.entities) == entity_ids
    assert home.domains(_CONTACT) == domains


@pytest.mark.asyncio
async def test_notify_entities_do_not_need_the_debug_mode(home) -> None:
    """They were left out together with the text entities of that mode."""
    await home.start("bool")
    assert home.domains(_PLAY) == ["notify"]
    assert home.domains(_FEED) == ["button", "notify"]

    await home.start("bool", debug=True)
    assert home.domains(_PLAY) == ["notify", "text"]
    assert home.domains(_FEED) == ["button", "notify", "text"]


@pytest.mark.asyncio
async def test_a_changed_option_removes_only_what_it_turns_off(home) -> None:
    await home.start("bool", "text", debug=True)
    kept = {
        entity_id for entity_id, entry in home.reg.entities.items()
        if not (entry.domain == "text"
                or (entry.domain == "sensor" and "contact" in entity_id))}

    removed = await home.start("bool")

    assert sorted(e.split(".", 1)[0] for e in removed) == [
        "sensor", "text", "text"]
    assert set(home.reg.entities) == kept

    removed = await home.start("text")

    assert [e.split(".", 1)[0] for e in removed] == ["binary_sensor"]
    assert home.domains(_CONTACT) == ["sensor"]


@pytest.mark.asyncio
async def test_a_filtered_item_leaves_every_domain(home) -> None:
    await home.start("bool", "text", debug=True)

    removed = await home.start(
        "bool", "text", debug=True, filtered=(_CONTACT, _PLAY))

    assert sorted(e.split(".", 1)[0] for e in removed) == [
        "binary_sensor", "notify", "sensor", "text"]
    assert not home.domains(_CONTACT) and not home.domains(_PLAY)
    assert home.domains(_FEED) == ["button", "notify", "text"]


@pytest.mark.asyncio
async def test_an_old_unique_id_with_the_domain_is_found(home) -> None:
    """This fork's unique IDs started with the domain before r14."""
    await home.start("bool")
    entry = next(e for e in home.reg.entities.values()
                 if e.domain == "binary_sensor")
    home.reg.async_update_entity(
        entry.entity_id, new_unique_id=f"binary_sensor.{entry.unique_id}")

    assert await home.start("text") == [entry.entity_id]


@pytest.mark.asyncio
async def test_another_entry_keeps_its_entity(home) -> None:
    """Two accounts can share a device, and with it the unique ID."""
    await home.start("bool")
    entry = next(e for e in home.reg.entities.values()
                 if e.domain == "binary_sensor")
    xiaomi_home._async_remove_from_registry(
        home.hass, "another_entry", "binary_sensor", entry.unique_id)

    assert home.reg.async_get(entry.entity_id) is not None
