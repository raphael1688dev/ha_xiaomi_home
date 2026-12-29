"""Subscriptions that are retried while the MQTT connection is lost.

The pending handler used to give up on a topic after three failures, raise
KeyError when paho ran on_disconnect inside subscribe(), and leave a fired
timer handle behind, after which no new subscription was ever sent. With
paho 2.x keeping is_connected() True after it dropped its socket, the
gateway sub-devices then delivered no events until a reload.
"""
# pylint: disable=protected-access
import threading
from unittest.mock import MagicMock

from paho.mqtt.client import MQTT_ERR_QUEUE_SIZE, MQTT_ERR_SUCCESS

from .test_mips_paho_v2 import (  # pylint: disable=unused-import
    _logged, fixture_connected)
from .test_mips_reconnect import _client

TOPICS = ['device/1/up/#', 'device/2/up/#', 'device/3/up/#']


def _handle(mips) -> None:
    mips._MipsClient__mips_sub_internal_pending_handler(None)


def _pending(mips, topics=None) -> None:
    mips._mips_sub_pending_map = {topic: 0 for topic in topics or TOPICS}
    mips._mips_sub_pending_timer = MagicMock()  # the handle that fired


def test_disconnect_inside_subscribe(connected) -> None:
    """paho writes the SUBSCRIBE at once and reports the lost connection
    from inside subscribe(); the handler stops without a KeyError."""
    mips, mqtt, broker, logger = connected
    mips._mqtt_fd = broker.client_sock.fileno()
    _pending(mips)

    def sock_send(buf) -> int:
        del buf
        raise ConnectionResetError(104, 'Connection reset by peer')
    mqtt._sock_send = sock_send
    _handle(mips)

    assert mips._mqtt_state is False
    assert not mips._mips_sub_pending_map
    assert mips._mips_sub_pending_timer is None
    assert mips._mips_reconnect_timer is not None
    assert not logger.error.called


def test_lost_socket_reconnects_instead_of_dropping_topics(connected) -> None:
    """is_connected() is True but paho has no socket: subscribe() returns
    MQTT_ERR_NO_CONN. That is not counted as a failed try; the client
    reconnects, and _on_mips_connect subscribes every topic again."""
    mips, mqtt, broker, logger = connected
    mips._mqtt_fd = broker.client_sock.fileno()
    mqtt._sock = None
    assert mqtt.is_connected()
    _pending(mips)
    _handle(mips)

    assert mips._mqtt_state is False
    assert mips._mqtt_fd == -1
    assert mips._mips_reconnect_timer is not None
    assert mips._mips_sub_pending_timer is None
    assert not logger.error.called
    assert _logged(logger, 'info', 'mips socket lost without a disconnect')


def test_loop_notices_a_lost_socket(connected) -> None:
    """Without pending topics, the 1 s MQTT loop finds the lost socket."""
    mips, mqtt, broker, _ = connected
    mips._mqtt_fd = broker.client_sock.fileno()
    mips.main_loop.is_closed.return_value = False
    mqtt._sock = None
    mips._MipsClient__mqtt_loop_handler()

    assert mips._mqtt_state is False
    assert mips._mqtt_fd == -1
    assert mips._mips_reconnect_timer is not None


def test_lost_socket_waits_for_a_scheduled_reconnect(connected) -> None:
    mips, mqtt, broker, _ = connected
    mips._mqtt_fd = broker.client_sock.fileno()
    mips._mips_reconnect_timer = timer = MagicMock()
    mqtt._sock = None
    mips._MipsClient__mips_recover_lost_socket()

    assert mips._mips_reconnect_timer is timer
    assert mips._mqtt_state is True


def _mock_mqtt(mips, result) -> MagicMock:
    mqtt = MagicMock()
    mqtt.is_connected.return_value = True
    mqtt.subscribe.return_value = (result, None)
    mips._mqtt = mqtt
    return mqtt


def test_failing_topic_is_kept_and_retried_slowly() -> None:
    mips, _, logger = _client()
    _mock_mqtt(mips, MQTT_ERR_QUEUE_SIZE)
    _pending(mips, TOPICS[:1])
    for _ in range(6):
        _handle(mips)

    assert mips._mips_sub_pending_map == {TOPICS[0]: 6}
    errors = [call for call in logger.error.call_args_list
              if 'mips sub internal failed' in str(call.args[0])]
    assert len(errors) == 1
    intervals = [call.args[0]
                 for call in mips._internal_loop.call_later.call_args_list]
    assert intervals[:2] == [mips.MIPS_SUB_INTERVAL] * 2
    assert intervals[2:] == [mips.MIPS_SUB_SLOW_INTERVAL] * 4


def test_subscribed_topics_leave_the_pending_map() -> None:
    mips, _, _ = _client()
    mqtt = _mock_mqtt(mips, MQTT_ERR_SUCCESS)
    _pending(mips)
    _handle(mips)

    assert mqtt.subscribe.call_count == len(TOPICS)
    assert not mips._mips_sub_pending_map
    assert mips._mips_sub_pending_timer is None


def test_fired_handle_is_cleared_while_disconnected() -> None:
    """A stale handle made _mips_sub_internal skip scheduling forever."""
    mips, _, logger = _client()
    mqtt = _mock_mqtt(mips, MQTT_ERR_SUCCESS)
    mqtt.is_connected.return_value = False
    _pending(mips)
    _handle(mips)

    assert mips._mips_sub_pending_timer is None
    assert not logger.error.called

    mqtt.is_connected.return_value = True
    mips._MipsClient__thread_check = lambda: None
    mips._mips_sub_internal('device/4/up/#')
    assert mips._mips_sub_pending_timer is not None


def test_an_unsubscribed_topic_is_not_subscribed_later(connected) -> None:
    """A topic waits 10 ms, or longer after a failed try. One that was
    unsubscribed meanwhile was subscribed after that, for good."""
    mips, mqtt, _, _ = connected
    mips._mips_thread = threading.current_thread()
    mqtt.subscribe = MagicMock(return_value=(MQTT_ERR_SUCCESS, 1))
    _pending(mips)
    mips._mips_unsub_internal(TOPICS[1])
    _handle(mips)

    assert [c.args[0] for c in mqtt.subscribe.call_args_list] == [
        TOPICS[0], TOPICS[2]]
