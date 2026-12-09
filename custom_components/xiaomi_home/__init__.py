# -*- coding: utf-8 -*-
"""
The Xiaomi Home integration Init File.
"""
import logging
from functools import partial
from typing import Optional

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.components import persistent_notification
from homeassistant.helpers import (
    config_validation as cv,
    device_registry,
    entity_registry,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import slugify
import re

from .miot.common import slugify_did, MIoTHttp
from .miot.miot_storage import (
    DeviceManufacturer, MIoTStorage, MIoTCert)
from .miot.miot_spec import (
    MIoTSpecInstance, MIoTSpecParser, MIoTSpecService)
from .miot.const import (
    DEFAULT_INTEGRATION_LANGUAGE, DOMAIN, INTEGRATION_LANGUAGES,
    SHOWN_NON_STANDARD, SUPPORTED_PLATFORMS)
from .miot.miot_error import MIoTOauthError
from .miot.miot_device import MIoTDevice
from .miot.miot_client import MIoTClient, get_miot_instance_async
from .data import XiaomiHomeConfigEntry, XiaomiHomeData

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, hass_config: dict) -> bool:
    # pylint: disable=unused-argument
    hass.data.setdefault(DOMAIN, {})
    # {[entry_id:str]: MIoTClient}, miot client instance
    hass.data[DOMAIN].setdefault('miot_clients', {})
    MIoTHttp.set_shared_session(async_get_clientsession(hass))
    return True


def _hides_non_standard(model: str, item_type: str, spec_item) -> bool:
    """Whether "Hide non-standard created entities" drops this item.

    Non-standard items are hidden, except the properties and events of
    their model listed in SHOWN_NON_STANDARD.
    """
    if not spec_item.proprietary:
        return False
    if item_type not in ('property', 'event'):
        return True
    kind = 'prop' if item_type == 'property' else 'event'
    code = f'{kind}.{spec_item.service.iid}.{spec_item.iid}'
    return code not in SHOWN_NON_STANDARD.get(model, frozenset())


def _is_legacy_entity_id(
        entity_id: str, unique_ids: tuple[str, ...],
        legacy_prefix: str) -> bool:
    """Whether entity_id is in a format the integration no longer assigns.

    Only such IDs move to the current {did_tag}_{model}_{name} format. Any
    other ID that differs from the current one was picked by the user, or
    was built from a name or translation that changed since; renaming it
    would break the automations that use it.
    """
    object_id = entity_id.split('.', 1)[1]
    # Upstream Xiaomi Home, and this fork before r17, used the unique ID as
    # the entity ID: {brand}_{did_tag}_{model}_..., the device unique ID
    # followed by the entity's own part.
    if (object_id == legacy_prefix
            or object_id.startswith(f'{legacy_prefix}_')):
        return True
    # The migration before r17 moved entities whose ID had fallen back to
    # the unique ID.
    return any(object_id == slugify(uid) for uid in unique_ids)


async def _async_migrate_legacy_entity_ids(
        hass: HomeAssistant, entry_id: str,
        miot_devices: list[MIoTDevice]) -> None:
    """Move entity IDs in a legacy format to the {did}_{model}_{feature} one.

    An ID in the current format, or one the user picked, is kept even when
    it differs from the ID the current names would give.
    """
    er = entity_registry.async_get(hass)

    # Build a map of unique_id -> target entity_id
    expected_ids_map = {}
    legacy_prefixes = {}
    main_entity_uids = {}
    for device in miot_devices:
        device_ids = device.get_expected_entity_ids()
        # Add custom diagnostic sensors to migration map
        uid_control = f"{entry_id}_{device.did}_control_path"
        uid_ip = f"{entry_id}_{device.did}_ip_address"
        prefix = device.entity_id_prefix
        device_ids[uid_control] = f"sensor.{prefix}_control_path"
        device_ids[uid_ip] = f"sensor.{prefix}_ip_address"
        expected_ids_map.update(device_ids)
        legacy_prefixes.update(dict.fromkeys(
            device_ids, slugify(device.gen_device_unique_id())))

        main_entity_uids[device.gen_device_unique_id()] = prefix

    # --- Phase 1: Remove legacy action entity orphans ---
    # In the original Xiaomi code, MIoTActionEntity used unique_id = entity_id
    # (name-based).
    # Since r17 we use gen_action_unique_id (DID-based). The old entries can't
    # be matched by the new unique_id, so they become orphans while new
    # correctly-named entities are created alongside them. Clean up those
    # orphans first so there's no conflict.
    action_domains = {'notify', 'button'}
    entries_snapshot = list(
        entity_registry.async_entries_for_config_entry(er, entry_id))
    for entry in entries_snapshot:
        if (entry.domain in action_domains
                and entry.unique_id == entry.entity_id):
            # Old format: unique_id == entity_id (name-based). Remove so
            # platform can
            # freshly register with stable DID-based entity_id + new unique_id.
            try:
                er.async_remove(entry.entity_id)
                _LOGGER.info(
                    'Removed legacy action entity orphan %s (old '
                    'unique_id==entity_id format)',
                    entry.entity_id,
                )
            except Exception as err:  # pylint: disable=broad-exception-caught
                _LOGGER.warning(
                    'Failed to remove legacy action entity %s: %s',
                    entry.entity_id, err,
                )

    # --- Phase 2: Migrate remaining entities to stable entity_id format ---
    for entry in entity_registry.async_entries_for_config_entry(er, entry_id):
        new_entity_id = None

        # Legacy unique_ids had the domain prefix (e.g.
        # binary_sensor.xiaomi_cn_blt_...)
        # The new format generated by gen_prop_unique_id does not.
        match_id = entry.unique_id
        if match_id not in expected_ids_map and match_id.startswith(
                f"{entry.domain}."):
            match_id = match_id.split('.', 1)[1]

        if match_id in expected_ids_map:
            target_id = expected_ids_map[match_id]
            if target_id == 'unknown':
                # Main entity
                prefix = main_entity_uids.get(match_id)
                if prefix:
                    new_entity_id = f"{entry.domain}.{prefix}"
            else:
                # Sub entity
                new_entity_id = target_id
                # Fix domain if necessary (e.g. sometimes it gets overridden)
                if new_entity_id:
                    domain, object_id = new_entity_id.split('.', 1)
                    if domain != entry.domain:
                        new_entity_id = f"{entry.domain}.{object_id}"

        if not new_entity_id or new_entity_id == entry.entity_id:
            continue
        if not _is_legacy_entity_id(
                entry.entity_id, (entry.unique_id, match_id),
                legacy_prefixes[match_id]):
            _LOGGER.debug(
                'Keeping entity ID %s, the current names would give %s',
                entry.entity_id, new_entity_id)
            continue
        try:
            er.async_update_entity(entry.entity_id,
                                   new_entity_id=new_entity_id)
            _LOGGER.info(
                'Migrated entity %s to modern stable format %s',
                entry.entity_id, new_entity_id
            )
        except ValueError as err:
            _LOGGER.warning(
                'Failed to migrate entity %s to %s: %s',
                entry.entity_id, new_entity_id, err
            )


def _async_cleanup_entity_registry(hass: HomeAssistant, entry_id: str) -> None:
    """Clean up invalid entities from the entity registry."""
    er = entity_registry.async_get(hass=hass)
    entries_to_remove = entity_registry.async_entries_for_config_entry(
        er, entry_id)
    if not isinstance(entries_to_remove, list):
        entries_to_remove = list(entries_to_remove)

    for entry in entries_to_remove:
        if (
            entry.entity_id.startswith(f'{DOMAIN}.')
            or entry.entity_id.split('.', 1)[0] not in SUPPORTED_PLATFORMS
        ):
            er.async_remove(entity_id=entry.entity_id)


async def _async_remove_deleted_devices(
    hass: HomeAssistant,
    entry_id: str,
    entry_data: dict,
    miot_client: MIoTClient,
) -> None:
    """Remove deleted devices from HA device registry."""
    devices_remove = (await miot_client.miot_storage.load_user_config_async(
        uid=entry_data['uid'],
        cloud_server=entry_data['cloud_server'],
        keys=['devices_remove'])).get('devices_remove', [])

    if isinstance(devices_remove, list) and devices_remove:
        dr = device_registry.async_get(hass)
        for did in devices_remove:
            identifier = (
                DOMAIN,
                slugify_did(cloud_server=entry_data['cloud_server'], did=did))
            device_entry = dr.async_get_device_by_identifier(
                identifier, config_entry_id=entry_id)
            if not device_entry:
                _LOGGER.error('remove device not found, %s', did)
                continue
            dr.async_remove_device(device_id=device_entry.id)
            _LOGGER.info(
                'delete device entry, %s, %s', did, device_entry.id)
        await miot_client.miot_storage.update_user_config_async(
            uid=entry_data['uid'],
            cloud_server=entry_data['cloud_server'],
            config={'devices_remove': []})


async def async_setup_entry(
    hass: HomeAssistant, config_entry: XiaomiHomeConfigEntry
) -> None:
    """Set up an entry."""
    def ha_persistent_notify(
        notify_id: str, title: Optional[str] = None,
        message: Optional[str] = None
    ) -> None:
        """Send messages in Notifications dialog box."""
        if title:
            persistent_notification.async_create(
                hass=hass,  message=message or '',
                title=title, notification_id=notify_id)
        else:
            persistent_notification.async_dismiss(
                hass=hass, notification_id=notify_id)

    entry_id = config_entry.entry_id
    entry_data = dict(config_entry.data)

    # Only English is supported; migrate entries set up with another language
    if entry_data.get('integration_language') not in INTEGRATION_LANGUAGES:
        _LOGGER.info(
            'migrate integration language %s to %s, %s',
            entry_data.get('integration_language'),
            DEFAULT_INTEGRATION_LANGUAGE, entry_id)
        entry_data['integration_language'] = DEFAULT_INTEGRATION_LANGUAGE
        hass.config_entries.async_update_entry(config_entry, data=entry_data)

    ha_persistent_notify(
        notify_id=f'{entry_id}.oauth_error', title=None, message=None)

    try:
        miot_client: MIoTClient = await get_miot_instance_async(
            hass=hass, entry_id=entry_id,
            entry_data=entry_data,
            persistent_notify=ha_persistent_notify)
        # Xiaomi rejected the stored login: ask for a new one through Home
        # Assistant's reauthentication. The entry stays loaded, local control
        # through the gateway or LAN keeps working meanwhile.
        miot_client.on_auth_rejected = partial(
            config_entry.async_start_reauth, hass)
        if miot_client.auth_rejected:
            config_entry.async_start_reauth(hass)
        # Spec parser
        spec_parser = MIoTSpecParser(
            lang=entry_data.get(
                'integration_language', DEFAULT_INTEGRATION_LANGUAGE),
            storage=miot_client.miot_storage,
            loop=miot_client.main_loop
        )
        await spec_parser.init_async()
        # Manufacturer
        manufacturer: DeviceManufacturer = DeviceManufacturer(
            storage=miot_client.miot_storage,
            loop=miot_client.main_loop)
        await manufacturer.init_async()
        miot_devices: list[MIoTDevice] = []
        _async_cleanup_entity_registry(hass, entry_id)
        er = entity_registry.async_get(hass=hass)
        er_entries = list(
            entity_registry.async_entries_for_config_entry(er, entry_id))

        # Remove entities from HA entity registry
        def _remove_from_registry_by_uid(unique_ids: list[str]) -> None:
            for uid in unique_ids:
                for entry in er_entries:
                    match_id = entry.unique_id
                    if match_id != uid and match_id.startswith(
                            f"{entry.domain}."):
                        match_id = match_id.split('.', 1)[1]

                    if match_id == uid:
                        er.async_remove(entry.entity_id)
                        er_entries.remove(entry)
                        break

        for did, info in miot_client.device_list.items():
            spec_instance = await spec_parser.parse(urn=info['urn'])
            if not isinstance(spec_instance, MIoTSpecInstance):
                _LOGGER.error('spec content is None, %s, %s', did, info)
                continue
            device: MIoTDevice = MIoTDevice(
                miot_client=miot_client,
                device_info={
                    **info, 'manufacturer': manufacturer.get_name(
                        info.get('manufacturer', ''))},
                spec_instance=spec_instance)
            miot_devices.append(device)
            device.spec_transform()

            # Remove filter entities and non-standard entities using helper
            # function
            def _filter_platform(platform_dict: dict,
                                 item_type: str,
                                 uid_gen_func,
                                 has_description=False,
                                 model: str = info.get('model', '')):
                if platform not in platform_dict:
                    return
                kept_items = []
                for item in platform_dict[platform]:
                    spec_item = item.spec if item_type == 'service' else item
                    if (item_type == 'service' and
                            not isinstance(spec_item, MIoTSpecService)):
                        kept_items.append(item)
                        continue
                    if spec_item.need_filter or (
                            miot_client.hide_non_standard_entities and
                            _hides_non_standard(model, item_type,
                                                spec_item)):
                        uids_to_remove = []
                        if has_description:
                            uids_to_remove.append(
                                uid_gen_func(siid=spec_item.iid,
                                             description=spec_item.description,
                                             slugify_description=False))
                            uids_to_remove.append(
                                uid_gen_func(siid=spec_item.iid,
                                             description=spec_item.description))
                        elif item_type == 'property':
                            uids_to_remove.append(
                                uid_gen_func(spec_name=spec_item.name,
                                             siid=spec_item.service.iid,
                                             piid=spec_item.iid))
                        elif item_type == 'event':
                            uids_to_remove.append(
                                uid_gen_func(spec_name=spec_item.name,
                                             siid=spec_item.service.iid,
                                             eiid=spec_item.iid))
                        elif item_type == 'action':
                            uids_to_remove.append(
                                uid_gen_func(spec_name=spec_item.name,
                                             siid=spec_item.service.iid,
                                             aiid=spec_item.iid))
                        _remove_from_registry_by_uid(uids_to_remove)
                    else:
                        kept_items.append(item)
                platform_dict[platform] = kept_items

            for platform in SUPPORTED_PLATFORMS:
                _filter_platform(device.entity_list, 'service',
                                 device.gen_service_unique_id, True)
                _filter_platform(device.prop_list, 'property',
                                 device.gen_prop_unique_id, False)
                _filter_platform(device.event_list, 'event',
                                 device.gen_event_unique_id, False)
                _filter_platform(device.action_list, 'action',
                                 device.gen_action_unique_id, False)

            # Action debug
            if not miot_client.action_debug:
                uids_to_remove = []
                for action in device.action_list.get('notify', []):
                    uids_to_remove.append(
                        device.gen_action_unique_id(spec_name=action.name,
                                                    siid=action.service.iid,
                                                    aiid=action.iid))
                _remove_from_registry_by_uid(uids_to_remove)
                device.action_list['notify'] = []

            # Binary sensor display
            if not miot_client.display_binary_bool:
                for prop in device.prop_list.get('binary_sensor', []):
                    _remove_from_registry_by_uid([
                        device.gen_prop_unique_id(spec_name=prop.name,
                                                  siid=prop.service.iid,
                                                  piid=prop.iid)
                    ])
            if not miot_client.display_binary_text:
                for prop in device.prop_list.get('binary_sensor', []):
                    _remove_from_registry_by_uid([
                        device.gen_prop_unique_id(spec_name=prop.name,
                                                  siid=prop.service.iid,
                                                  piid=prop.iid)
                    ])

        config_entry.runtime_data = XiaomiHomeData(
            miot_client=miot_client, devices=miot_devices)

        # Pre-register devices in the device registry.
        # This prevents a race condition where HA generates entity_ids for
        # sub-entities
        # before the device is fully registered, causing it to fall back to
        # unique_id.
        dr = device_registry.async_get(hass)
        for device in miot_devices:
            if device.device_info:
                dr.async_get_or_create_from_info(
                    config_entry_id=entry_id,
                    device_info=device.device_info)

        # Register a migration script to fix any existing fallback entity_ids
        # generated in previous sessions due to the race condition, and migrate
        # to the new format.
        await _async_migrate_legacy_entity_ids(hass, entry_id, miot_devices)

        await hass.config_entries.async_forward_entry_setups(
            config_entry, SUPPORTED_PLATFORMS)

        # Remove the deleted devices
        await _async_remove_deleted_devices(
            hass, entry_id, entry_data, miot_client)

        await spec_parser.deinit_async()
        await manufacturer.deinit_async()

    except MIoTOauthError as oauth_error:
        ha_persistent_notify(
            notify_id=f'{entry_id}.oauth_error',
            title='Xiaomi Home Oauth Error',
            message=f'Please re-add.\r\nerror: {oauth_error}'
        )
    except Exception as err:
        miot_client: MIoTClient = hass.data[DOMAIN].get('miot_clients', {}).pop(
            entry_id, None)
        if miot_client:
            await miot_client.deinit_async()
        raise err


async def async_unload_entry(
    hass: HomeAssistant, config_entry: XiaomiHomeConfigEntry
) -> None:
    """Unload the entry."""
    entry_id = config_entry.entry_id
    # Raises when a platform fails to unload: the entry then stays loaded
    # with its client, instead of reporting success while entities remain
    await hass.config_entries.async_unload_platforms_or_raise(
        config_entry, SUPPORTED_PLATFORMS)
    # Remove integration data
    miot_client: MIoTClient = hass.data[DOMAIN]['miot_clients'].pop(
        entry_id, None)
    if miot_client:
        await miot_client.deinit_async()
    if not hass.data[DOMAIN]['miot_clients']:
        await _async_stop_shared_services(hass)


async def _async_stop_shared_services(hass: HomeAssistant) -> None:
    """Stop the services the entries share once the last one is gone.

    They used to keep running (network probes every 30 s, the mDNS browser,
    LAN control) until Home Assistant restarted. LAN control first, it uses
    the other two; the next setup creates them again.
    """
    for key in ('miot_lan', 'mips_service', 'miot_network'):
        if (service := hass.data[DOMAIN].pop(key, None)) is not None:
            await service.deinit_async()


def _get_storage(hass: HomeAssistant, entry_data: dict) -> MIoTStorage:
    """The shared storage, created when nothing set it up in this run."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if (storage := domain_data.get('miot_storage')) is None:
        storage = MIoTStorage(entry_data['storage_path'])
        domain_data['miot_storage'] = storage
    return storage


async def async_remove_entry(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> None:
    """Remove the entry."""
    entry_data = dict(config_entry.data)
    uid: str = entry_data['uid']
    cloud_server: str = entry_data['cloud_server']
    miot_storage = _get_storage(hass, entry_data)
    miot_cert: MIoTCert = MIoTCert(
        storage=miot_storage, uid=uid, cloud_server=cloud_server)

    # Clean device list
    await miot_storage.remove_async(
        domain='miot_devices', name=f'{uid}_{cloud_server}', type_=dict)
    # Clean user configuration
    await miot_storage.update_user_config_async(
        uid=uid, cloud_server=cloud_server, config=None)
    # Clean cert file
    await miot_cert.remove_user_cert_async()
    await miot_cert.remove_user_key_async()


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    device_entry: device_registry.DeviceEntry
) -> bool:
    """Remove the device."""
    if len(device_entry.identifiers) != 1:
        _LOGGER.error(
            'remove device failed, invalid identifiers, %s, %s',
            device_entry.id, device_entry.identifiers)
        return False
    identifiers = list(device_entry.identifiers)[0]
    if identifiers[0] != DOMAIN:
        _LOGGER.error(
            'remove device failed, invalid domain, %s, %s',
            device_entry.id, device_entry.identifiers)
        return False

    miot_client: Optional[MIoTClient] = hass.data[DOMAIN].get(
        'miot_clients', {}).get(config_entry.entry_id)
    if miot_client is None:
        # The entry is not loaded (disabled or failed): a device it still
        # caches would come back when it loads, a stale one can go
        entry_data = dict(config_entry.data)
        uid, cloud_server = entry_data['uid'], entry_data['cloud_server']
        cached = await _get_storage(hass, entry_data).load_async(
            domain='miot_devices', name=f'{uid}_{cloud_server}',
            type_=dict) or {}
        stale = all(
            slugify_did(cloud_server=cloud_server, did=did)
            != identifiers[1] for did in cached)
        _LOGGER.info('remove device of an unloaded entry, %s, allowed: %s',
                     identifiers[1], stale)
        return stale

    # Remove device
    await miot_client.remove_device2_async(did_tag=identifiers[1])
    device_registry.async_get(hass).async_remove_device(device_entry.id)
    _LOGGER.info(
        'remove device, %s, %s', identifiers[1], device_entry.id)
    return True
