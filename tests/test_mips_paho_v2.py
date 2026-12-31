"""The MQTT callbacks driven by paho's own dispatch (callback API v2).

A fake MQTT v5 broker on a local socket pair sends CONNACK and DISCONNECT
packets, so paho decodes them and calls our callbacks with the arguments
callback API v2 really passes. What the Xiaomi cloud and the central hub
gateway send in practice can only be seen on a real installation.
"""
# pylint: disable=protected-access
import logging
import socket
import ssl
import threading
import warnings
from unittest.mock import MagicMock

import pytest
from paho.mqtt.client import CallbackAPIVersion, MQTTv5

from custom_components.xiaomi_home.miot.miot_mips import (
    MipsCloudClient, _MipsCloudMQTTClient)

from .test_mips_reconnect import _client

CONNACK_OK = bytes([0x20, 0x03, 0x00, 0x00, 0x00])
CONNACK_NOT_AUTHORIZED = bytes([0x20, 0x03, 0x00, 0x87, 0x00])
# paho 2.1 reads the reason code of a DISCONNECT only when properties
# follow it; the property here is a reason string "bye"
DISCONNECT_NOT_AUTHORIZED = bytes(
    [0xE0, 0x08, 0x87, 0x06, 0x1F, 0x00, 0x03]) + b'bye'


class _Broker:
    """The broker end of a socket pair handed to paho as its connection."""

    def __init__(self) -> None:
        self.server, self.client_sock = socket.socketpair()
        self.server.settimeout(2)

    def send(self, packet: bytes) -> None:
        self.server.sendall(packet)

    def close(self) -> None:
        self.server.close()


def _mips_with_paho() -> tuple[MipsCloudClient, _MipsCloudMQTTClient,
                               _Broker, MagicMock]:
    """Our client wired to a paho client exactly as __mips_loop_thread does,
    with the TCP/TLS socket replaced by the fake broker."""
    mips, _, logger = _client()
    mips._mqtt_state = False
    mips._mqtt_timer = None
    mips._mqtt_fd = -1
    mips._mips_sub_pending_timer = None
    mips._mips_sub_pending_map = {}
    mips._mips_state_sub_map = {}
    mips._mips_state_sub_map_lock = threading.Lock()
    mips._event_connect = MagicMock()
    mips._event_disconnect = MagicMock()
    broker = _Broker()

    with warnings.catch_warnings():
        warnings.simplefilter('error', DeprecationWarning)
        mqtt = _MipsCloudMQTTClient(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id='test', protocol=MQTTv5)
    mqtt._create_socket = lambda: broker.client_sock
    mqtt.on_connect = mips._MipsClient__on_connect
    mqtt.on_connect_fail = mips._MipsClient__on_connect_failed
    mqtt.on_disconnect = mips._MipsClient__on_disconnect
    mqtt.on_message = mips._MipsClient__on_message
    mqtt.on_log = mips._MipsClient__on_mqtt_log
    mqtt.suppress_exceptions = False  # a wrong signature fails the test
    mips._mqtt = mqtt
    assert mqtt.connect('broker.test', 1883) == 0
    assert broker.server.recv(1024)[0] == 0x10  # CONNECT
    return mips, mqtt, broker, logger


def _logged(logger: MagicMock, level: str, text: str) -> bool:
    return any(text in str(call.args[0])
               for call in getattr(logger, level).call_args_list)


@pytest.fixture(name='connected')
def fixture_connected():
    mips, mqtt, broker, logger = _mips_with_paho()
    broker.send(CONNACK_OK)
    mqtt.loop_read()
    yield mips, mqtt, broker, logger
    broker.close()


def test_connect_through_paho(connected) -> None:
    mips, mqtt, _, logger = connected
    assert mqtt.is_connected()
    assert mips._mqtt_state is True
    assert _logged(logger, 'info', 'mips connect')
    mips._internal_loop.call_soon.assert_called()  # _on_mips_connect


def test_broker_rejects_the_login() -> None:
    """A refused CONNACK is not an error log any more; its reason is kept
    for the warning about a lasting outage, and a retry is scheduled."""
    mips, mqtt, broker, logger = _mips_with_paho()
    broker.send(CONNACK_NOT_AUTHORIZED)
    mqtt.loop_read()

    assert mips._mqtt_state is False
    assert mips._mips_failure_reason == 'Not authorized'
    assert not logger.error.called
    assert mips._mips_reconnect_timer is not None
    broker.close()


def test_broker_disconnects_a_rejected_session(connected) -> None:
    mips, mqtt, broker, logger = connected
    broker.send(DISCONNECT_NOT_AUTHORIZED)
    mqtt.loop_read()

    assert mips._mqtt_state is False
    assert _logged(logger, 'warning', 'mips disconnect, Not authorized')
    assert mips._mips_failure_reason == 'Not authorized'
    assert mips._mips_reconnect_timer is not None


@pytest.mark.parametrize('packet', [
    bytes([0xE0, 0x00]),
    # Session taken over, without properties: paho drops the code
    bytes([0xE0, 0x01, 0x8E]), bytes([0xE0, 0x02, 0x8E, 0x00])])
def test_broker_disconnects_without_a_readable_reason(
    connected, packet
) -> None:
    mips, mqtt, broker, _ = connected
    broker.send(packet)
    mqtt.loop_read()

    assert mips._mqtt_state is False
    assert mips._mips_failure_reason in (
        'disconnected by the broker',
        'Session taken over')  # if a later paho reads the code
    assert mips._mips_reconnect_timer is not None


def test_lost_connection_is_quiet(connected) -> None:
    """paho reports a dropped socket as "Unspecified error" from the
    client side; it is retried with a debug log only."""
    mips, mqtt, broker, logger = connected
    broker.close()
    mqtt.loop_read()

    assert mips._mqtt_state is False
    assert _logged(logger, 'debug', 'mips disconnect, Unspecified error')
    assert not _logged(logger, 'info', 'mips disconnect')
    assert mips._mips_failure_reason == 'connection lost'
    assert mips._mips_reconnect_timer is not None


def _wait_in_vain(mqtt) -> None:
    """The keepalive time passes without a packet from the broker."""
    mqtt._last_msg_in -= mqtt.keepalive
    mqtt._last_msg_out -= mqtt.keepalive
    mqtt.loop_misc()


def test_unanswered_login_is_named_in_the_warning() -> None:
    """A broker that takes every connection and never answers the login.

    Seen after a restart: the warning came after three tries of 60 s, and
    it had no reason, because paho has no error to report."""
    mips, mqtt, broker, logger = _mips_with_paho()
    _wait_in_vain(mqtt)

    assert mips._mips_failure_reason == 'the broker did not answer the login'
    assert mips._mips_reconnect_timer is not None
    mips._mips_failure_since -= mips.MIPS_FAILURE_WARNING_DELAY
    mips._mips_reconnect_timer = None
    mips._MipsClient__mips_try_reconnect()
    msg, *args = logger.warning.call_args.args
    assert ('remains unavailable (the broker did not answer the login); '
            'retrying') in msg % tuple(args)
    broker.close()


def test_connection_closed_during_the_login_has_a_reason() -> None:
    mips, mqtt, broker, _ = _mips_with_paho()
    broker.close()
    mqtt.loop_read()

    assert mips._mips_failure_reason == 'connection lost during the login'
    assert mips._mips_reconnect_timer is not None


def test_broker_that_stops_answering_has_a_reason(connected) -> None:
    mips, mqtt, _, _ = connected
    _wait_in_vain(mqtt)  # paho sends a ping
    assert mips._mqtt_state is True
    _wait_in_vain(mqtt)

    assert mips._mqtt_state is False
    assert mips._mips_failure_reason == 'the broker stopped answering'
    assert mips._mips_reconnect_timer is not None


def test_own_disconnect_is_logged_as_info(connected) -> None:
    mips, mqtt, _, logger = connected
    mqtt.disconnect()
    mqtt.loop_write()  # paho reports it once the packet is sent

    assert mips._mqtt_state is False
    assert mips._mips_failure_reason is None
    assert _logged(logger, 'info', 'mips disconnect, Normal disconnection')


def _lose_connection(mqtt, error: OSError) -> None:
    """The next read fails the way the socket or TLS layer reports it."""
    def sock_recv(bufsize: int) -> bytes:
        del bufsize
        raise error
    mqtt._sock_recv = sock_recv
    mqtt.loop_read()


CERT_EXPIRED = ssl.SSLError(
    1, '[SSL: SSLV3_ALERT_CERTIFICATE_EXPIRED] ssl/tls alert certificate '
    'expired (_ssl.c:2710)')


@pytest.mark.parametrize('error', [
    CERT_EXPIRED, ConnectionResetError(54, 'Connection reset by peer')])
def test_socket_errors_are_not_paho_errors(connected, caplog, error) -> None:
    """paho logged every lost connection at ERROR under paho.mqtt.client,
    so a gateway that kept refusing the handshake logged one each retry
    (upstream issue XiaoMi/ha_xiaomi_home#1700). The error is now a debug
    log and the reason of the lasting-outage warning."""
    mips, mqtt, _, logger = connected
    with caplog.at_level(logging.DEBUG, logger='paho.mqtt.client'):
        _lose_connection(mqtt, error)

    assert mips._mqtt_state is False
    assert not caplog.records
    assert not logger.error.called
    assert _logged(logger, 'debug', 'mqtt failed to receive on socket')
    assert mips._mips_failure_reason == str(error)
    assert mips._mips_reconnect_timer is not None


def test_short_connections_are_reported_as_an_outage() -> None:
    """A broker that accepts every connection and closes it seconds later
    (XiaoMi/ha_xiaomi_home#1910) made every device unavailable for hours
    without a warning: each connection had ended the outage."""
    mips, mqtt, broker, logger = _mips_with_paho()
    clock = mips._internal_loop.time

    def accept() -> None:
        broker.send(CONNACK_OK)
        mqtt.loop_read()
        assert mips._mqtt_state is True

    for _ in range(12):
        accept()
        stable_timer = mips._mips_stable_timer
        clock.now += 3
        _lose_connection(
            mqtt, ConnectionResetError(104, 'Connection reset by peer'))
        stable_timer.cancel.assert_called_once_with()
        # The next try does not have to wait longer than before
        assert mips._mips_reconnect_interval == 10
        clock.now += 10
        mips._mips_reconnect_timer = None
        broker = _Broker()
        mqtt._create_socket = lambda sock=broker.client_sock: sock
        del mqtt._sock_recv
        mqtt.connect('broker.test', 1883)

    assert logger.warning.call_count == 1
    assert 'Connection reset by peer' in str(logger.warning.call_args)

    accept()
    assert not _logged(logger, 'info', 'recovered')
    delay, end_outage = mips._internal_loop.call_later.call_args.args
    assert delay == mips.MIPS_STABLE_DELAY
    end_outage()
    assert _logged(logger, 'info', 'recovered')
    assert mips._mips_failure_since is None


def test_lasting_certificate_alert_mentions_the_clocks(connected) -> None:
    mips, mqtt, _, logger = connected
    _lose_connection(mqtt, CERT_EXPIRED)
    mips._mips_failure_since -= mips.MIPS_FAILURE_WARNING_DELAY
    mips._mips_reconnect_timer = None
    mips._MipsClient__mips_try_reconnect()

    msg, *args = logger.warning.call_args.args
    warning = msg % tuple(args)
    assert 'CERTIFICATE_EXPIRED' in warning
    assert 'check the clocks' in warning


def test_other_paho_messages_still_reach_its_logger(connected,
                                                    caplog) -> None:
    mips, _, _, _ = connected
    with caplog.at_level(logging.DEBUG, logger='paho.mqtt.client'):
        mips._MipsClient__on_mqtt_log(
            None, None, 8, 'Caught exception in on_message: boom')
        mips._MipsClient__on_mqtt_log(None, None, 16, 'Sending PINGREQ')

    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.ERROR, 'Caught exception in on_message: boom'),
        (logging.DEBUG, 'Sending PINGREQ')]
