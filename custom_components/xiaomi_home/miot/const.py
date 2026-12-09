# -*- coding: utf-8 -*-
"""Constants of the Xiaomi Home integration."""
from types import MappingProxyType

DOMAIN: str = 'xiaomi_home'
DEFAULT_NAME: str = 'Xiaomi Home'

DEFAULT_NICK_NAME: str = 'Xiaomi'

MIHOME_HTTP_API_TIMEOUT: int = 30
MIHOME_MQTT_KEEPALIVE: int = 60
# seconds, 3 days
MIHOME_CERT_EXPIRE_MARGIN: int = 3600*24*3

NETWORK_REFRESH_INTERVAL: int = 30

OAUTH2_CLIENT_ID: str = '2882303761520251711'
OAUTH2_AUTH_URL: str = 'https://account.xiaomi.com/oauth2/authorize'
DEFAULT_OAUTH2_API_HOST: str = 'ha.api.io.mi.com'
DEFAULT_CLOUD_BROKER_HOST: str = 'ha.mqtt.io.mi.com'

# seconds, 14 days
SPEC_STD_LIB_EFFECTIVE_TIME = 3600*24*14
# seconds, 14 days
MANUFACTURER_EFFECTIVE_TIME = 3600*24*14

# Use tuple to ensure immutability of global constants
SUPPORTED_PLATFORMS: tuple[str, ...] = (
    'binary_sensor',
    'button',
    'climate',
    'cover',
    'device_tracker',
    'event',
    'fan',
    'humidifier',
    'light',
    'media_player',
    'notify',
    'number',
    'select',
    'sensor',
    'switch',
    'text',
    'vacuum',
    'water_heater',
)

# Use set to optimize 'in' operator lookups to O(1) while maintaining
# immutability
UNSUPPORTED_MODELS: frozenset[str] = frozenset({
    'chuangmi.ir.v2',
    'era.airp.cwb03',
    'hmpace.motion.v6nfc',
    'k0918.toothbrush.t700'
})

# Wi-Fi devices that the central hub gateway lists but reports stale values
# for: it answers property reads with an old value and does not forward the
# device's property changes, while the device itself sends them over the LAN.
# While such a device is reachable over the LAN, it is subscribed, read and
# controlled over the LAN instead of through the gateway.
LAN_FIRST_MODELS: frozenset[str] = frozenset({
    'xiaomi.fishbowl.m200',
})

# Non-standard (vendor namespace) properties and events that are still
# created while "Hide non-standard created entities" is on, keyed by model.
# Codes follow spec_modify.yaml: prop.<siid>.<piid>, event.<siid>.<eiid>.
SHOWN_NON_STANDARD: MappingProxyType[str, frozenset[str]] = MappingProxyType({
    # Feeder status, feedings today, feeding protection and the feeding
    # result; the water temperature alert switch, limits and event
    'xiaomi.fishbowl.m200': frozenset({
        'prop.5.1', 'prop.5.2', 'prop.5.8', 'event.5.1',
        'prop.13.2', 'prop.13.3', 'prop.13.4', 'event.13.1',
    }),
})

DEFAULT_CLOUD_SERVER: str = 'cn'

# Use MappingProxyType to enforce read-only dictionary, preventing runtime
# modifications
CLOUD_SERVERS = MappingProxyType({
    'cn': 'China Mainland',
    'de': 'Europe',
    'i2': 'India',
    'ru': 'Russia',
    'sg': 'Singapore',
    'us': 'United States'
})

SUPPORT_CENTRAL_GATEWAY_CTRL: tuple[str, ...] = ('cn',)

DEFAULT_INTEGRATION_LANGUAGE: str = 'en'
# This fork only ships English; entries created with another language are
# migrated to English in async_setup_entry.
INTEGRATION_LANGUAGES = MappingProxyType({
    'en': 'English',
})

DEFAULT_COVER_DEAD_ZONE_WIDTH: int = 0
MIN_COVER_DEAD_ZONE_WIDTH: int = 0
MAX_COVER_DEAD_ZONE_WIDTH: int = 5

DEFAULT_CTRL_MODE: str = 'auto'

# Registered in Xiaomi OAuth 2.0 Service
# DO NOT CHANGE UNLESS YOU HAVE AN ADMINISTRATOR PERMISSION
OAUTH_REDIRECT_URL: str = 'http://homeassistant.local:8123'

# Keep certificate string formatting as-is to avoid altering SHA256 verification
MIHOME_CA_CERT_STR: str = '-----BEGIN CERTIFICATE-----\n' \
    'MIIBazCCAQ+gAwIBAgIEA/UKYDAMBggqhkjOPQQDAgUAMCIxEzARBgNVBAoTCk1p\n' \
    'amlhIFJvb3QxCzAJBgNVBAYTAkNOMCAXDTE2MTEyMzAxMzk0NVoYDzIwNjYxMTEx\n' \
    'MDEzOTQ1WjAiMRMwEQYDVQQKEwpNaWppYSBSb290MQswCQYDVQQGEwJDTjBZMBMG\n' \
    'ByqGSM49AgEGCCqGSM49AwEHA0IABL71iwLa4//4VBqgRI+6xE23xpovqPCxtv96\n' \
    '2VHbZij61/Ag6jmi7oZ/3Xg/3C+whglcwoUEE6KALGJ9vccV9PmjLzAtMAwGA1Ud\n' \
    'EwQFMAMBAf8wHQYDVR0OBBYEFJa3onw5sblmM6n40QmyAGDI5sURMAwGCCqGSM49\n' \
    'BAMCBQADSAAwRQIgchciK9h6tZmfrP8Ka6KziQ4Lv3hKfrHtAZXMHPda4IYCIQCG\n' \
    'az93ggFcbrG9u2wixjx1HKW4DUA5NXZG0wWQTpJTbQ==\n' \
    '-----END CERTIFICATE-----\n' \
    '-----BEGIN CERTIFICATE-----\n' \
    'MIIBjzCCATWgAwIBAgIBATAKBggqhkjOPQQDAjAiMRMwEQYDVQQKEwpNaWppYSBS\n' \
    'b290MQswCQYDVQQGEwJDTjAgFw0yMjA2MDkxNDE0MThaGA8yMDcyMDUyNzE0MTQx\n' \
    'OFowLDELMAkGA1UEBhMCQ04xHTAbBgNVBAoMFE1JT1QgQ0VOVFJBTCBHQVRFV0FZ\n' \
    'MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEdYrzbnp/0x/cZLZnuEDXTFf8mhj4\n' \
    'CVpZPwgj9e9Ve5r3K7zvu8Jjj7JF1JjQYvEC6yhp1SzBgglnK4L8xQzdiqNQME4w\n' \
    'HQYDVR0OBBYEFCf9+YBU7pXDs6K6CAQPRhlGJ+cuMB8GA1UdIwQYMBaAFJa3onw5\n' \
    'sblmM6n40QmyAGDI5sURMAwGA1UdEwQFMAMBAf8wCgYIKoZIzj0EAwIDSAAwRQIh\n' \
    'AKUv+c8v98vypkGMTzMwckGjjVqTef8xodsy6PhcSCq+AiA/n9mDs62hAo5zXyJy\n' \
    'Bs1s7mqXPf1XgieoxIvs1MqyiA==\n' \
    '-----END CERTIFICATE-----\n'

MIHOME_CA_CERT_SHA256: str = \
    '8b7bf306be3632e08b0ead308249e5f2b2520dc921ad143872d5fcc7c68d6759'

# Key set to True in property messages that come from a refresh (a poll of
# the cloud, gateway or LAN) instead of a push from the device. Entities
# ignore such values right after their own write, because a poll can still
# return the value from before the write.
PROP_MSG_POLLED: str = 'polled'

# Connect types that support LAN (local network) control.
# Used in miot_client.py, miot_device.py, and sensor.py to determine
# whether a device can be reached over the local network.
# Values: 0=WiFi, 8=BLE Mesh(WiFi), 12=WiFi+BLE, 23=WiFi+BLE Mesh
LAN_CAPABLE_CONNECT_TYPES: frozenset[int] = frozenset({0, 8, 12, 23})

# MiHome cloud API error codes for device status.
# Returned in the 'rc' field of cloud property-get responses.
# -704010000: Unauthorized — device has likely been deleted from the account
# -704042011: Device offline — the device is not reachable via cloud
MIHOME_ERR_DEVICE_REMOVED: int = -704010000
MIHOME_ERR_DEVICE_OFFLINE: int = -704042011
