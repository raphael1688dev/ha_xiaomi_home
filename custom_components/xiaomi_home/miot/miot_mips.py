# -*- coding: utf-8 -*-
"""MIoT Pub/Sub message bus (MQTT) for cloud and central hub gateway."""
import asyncio
import json
import logging
import os
import random
import re
import socket
import ssl
import struct
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Callable, Optional, final, Coroutine

from paho.mqtt.client import (
    LOGGING_LEVEL,
    MQTT_ERR_SUCCESS,
    MQTT_ERR_NO_CONN,
    MQTT_LOG_ERR,
    CallbackAPIVersion,
    Client,
    ConnectFlags,
    DisconnectFlags,
    MQTTv5,
    MQTTMessage)
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

# pylint: disable=relative-beyond-top-level
from .common import MIoTMatcher
from .const import (
    UNSUPPORTED_MODELS,
    MIHOME_MQTT_KEEPALIVE,
    DEFAULT_CLOUD_BROKER_HOST
)
from .miot_error import MIoTErrorCode, MIoTMipsError

_LOGGER = logging.getLogger(__name__)
# Where paho logs when it is given no logger of its own
_PAHO_LOGGER = logging.getLogger('paho.mqtt.client')
# paho logs these at ERROR whenever a connection is lost
_MQTT_SOCKET_ERRORS = ('failed to receive on socket: ', 'timeout on socket: ')
# What paho reports when nothing came from the broker for the keepalive time
_MQTT_NO_ANSWER = 'Keep alive timeout'

# Reply given to requests still pending when a gateway connection goes away
_MIPS_DISCONNECTED_REPLY = (
    '{"error":{"code":-10001, "message":"mips disconnected"}}')
# Seconds a caller waits beyond a request's own timeout before giving up
_REQUEST_TIMEOUT_MARGIN = 5

# Broker reason codes that mean the credentials were rejected
_MQTT_AUTH_REASONS = frozenset({
    'Bad user name or password', 'Bad username or password', 'Not authorized'})


class _MipsMsgTypeOptions(Enum):
    """MIoT Pub/Sub message type."""
    ID = 0
    RET_TOPIC = auto()
    PAYLOAD = auto()
    FROM = auto()
    MAX = auto()


class _MipsMessage:
    """MIoT Pub/Sub message."""
    mid: int = 0
    msg_from: Optional[str] = None
    ret_topic: Optional[str] = None
    payload: Optional[str] = None

    @staticmethod
    def unpack(data: bytes) -> '_MipsMessage':
        mips_msg = _MipsMessage()
        data_len = len(data)
        data_start = 0
        data_end = 0
        while data_start < data_len:
            data_end = data_start+5
            unpack_len, unpack_type = struct.unpack(
                '<IB', data[data_start:data_end])
            unpack_data = data[data_end:data_end+unpack_len]
            #  string end with \x00
            match unpack_type:
                case _MipsMsgTypeOptions.ID.value:
                    mips_msg.mid = int.from_bytes(
                        unpack_data, byteorder='little')
                case _MipsMsgTypeOptions.RET_TOPIC.value:
                    mips_msg.ret_topic = str(
                        unpack_data.strip(b'\x00'), 'utf-8')
                case _MipsMsgTypeOptions.PAYLOAD.value:
                    mips_msg.payload = str(unpack_data.strip(b'\x00'), 'utf-8')
                case _MipsMsgTypeOptions.FROM.value:
                    mips_msg.msg_from = str(
                        unpack_data.strip(b'\x00'), 'utf-8')
                case _:
                    pass
            data_start = data_end+unpack_len
        return mips_msg

    @staticmethod
    def pack(
        mid: int,
        payload: str,
        msg_from: Optional[str] = None,
        ret_topic: Optional[str] = None
    ) -> bytes:
        if mid is None or payload is None:
            raise MIoTMipsError('invalid mid or payload')
        pack_msg: bytes = b''
        # mid
        pack_msg += struct.pack('<IBI', 4, _MipsMsgTypeOptions.ID.value, mid)
        # msg_from
        if msg_from:
            pack_len = len(msg_from)
            pack_msg += struct.pack(
                f'<IB{pack_len}sx', pack_len+1,
                _MipsMsgTypeOptions.FROM.value, msg_from.encode('utf-8'))
        # ret_topic
        if ret_topic:
            pack_len = len(ret_topic)
            pack_msg += struct.pack(
                f'<IB{pack_len}sx', pack_len+1,
                _MipsMsgTypeOptions.RET_TOPIC.value, ret_topic.encode('utf-8'))
        # payload
        pack_len = len(payload)
        pack_msg += struct.pack(
            f'<IB{pack_len}sx', pack_len+1,
            _MipsMsgTypeOptions.PAYLOAD.value, payload.encode('utf-8'))
        return pack_msg

    def __str__(self) -> str:
        return f'{self.mid}, {self.msg_from}, {self.ret_topic}, {self.payload}'


@dataclass
class _MipsRequest:
    """MIoT Pub/Sub request."""
    mid: int
    on_reply: Callable[[str, Any], None]
    on_reply_ctx: Any
    timer: Optional[asyncio.TimerHandle]


@dataclass
class _MipsBroadcast:
    """MIoT Pub/Sub broadcast."""
    topic: str
    """
    param 1: msg topic
    param 2: msg payload
    param 3: handle_ctx
    """
    handler: Callable[[str, str, Any], None]
    handler_ctx: Any

    def __str__(self) -> str:
        return f'{self.topic}, {id(self.handler)}, {id(self.handler_ctx)}'


@dataclass
class _MipsState:
    """MIoT Pub/Sub state."""
    key: str
    """
    str: key
    bool: mips connect state
    """
    handler: Callable[[str, bool], Coroutine]


class MIoTDeviceState(Enum):
    """MIoT device state define."""
    DISABLE = 0
    OFFLINE = auto()
    ONLINE = auto()


@dataclass
class MipsDeviceState:
    """MIoT Pub/Sub device state."""
    did: Optional[str] = None
    """handler
    str: did
    MIoTDeviceState: online/offline/disable
    Any: ctx
    """
    handler: Optional[Callable[[str, MIoTDeviceState, Any], None]] = None
    handler_ctx: Any = None


class _MipsCloudMQTTClient(Client):
    """paho client adapted to the Xiaomi cloud broker.

    Allows literal hashes in device identifiers, and tries every broker
    address when one of them fails the TLS handshake.
    """
    _mips_failed_addrs: dict[str, float]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._mips_failed_addrs = {}

    @staticmethod
    def _filter_wildcard_len_check(sub: bytes) -> int:
        # Xiaomi's cloud broker permits hashes inside a DID, although standard
        # MQTT topic filters do not. Keep all other paho validation unchanged.
        # pylint: disable=protected-access
        parts: list[bytes] = sub.split(b'/')
        if (
            len(parts) >= 4 and parts[0] == b'device'
            and len(parts[1]) > 1 and b'#' in parts[1]
            and (parts[2] == b'state' or parts[2:4] in (
                [b'up', b'properties_changed'], [b'up', b'event_occured']))
        ):
            parts[1] = parts[1].replace(b'#', b'_')
            return Client._filter_wildcard_len_check(b'/'.join(parts))
        return Client._filter_wildcard_len_check(sub)

    def _create_socket(self):
        # The broker name resolves to several nodes. paho only moves on when
        # the TCP connect fails, so a node that accepts TCP but drops the TLS
        # handshake would keep the connection down. Try every address, least
        # recently failed first, keeping SNI and certificate checks on the
        # broker name.
        if self._transport != 'tcp' or not self._ssl or self._get_proxy():
            return super()._create_socket()
        addrs: list[str] = list(dict.fromkeys(
            info[4][0] for info in socket.getaddrinfo(
                self._host, self._port, type=socket.SOCK_STREAM)))
        addrs.sort(key=lambda addr: self._mips_failed_addrs.get(addr, 0))
        last_error: OSError = OSError(f'no address for {self._host}')
        for addr in addrs:
            sock: Optional[socket.socket] = None
            try:
                sock = socket.create_connection(
                    (addr, self._port), timeout=self._connect_timeout,
                    source_address=(self._bind_address, self._bind_port))
                ssl_sock = self._ssl_wrap_socket(sock)
            except OSError as error:  # ssl.SSLError is an OSError
                if sock:
                    sock.close()
                self._mips_failed_addrs[addr] = time.monotonic()
                last_error = error
                continue
            self._mips_failed_addrs.pop(addr, None)
            return ssl_sock
        raise last_error


class _MipsClient(ABC):
    """MIoT Pub/Sub client."""
    # pylint: disable=unused-argument
    MQTT_INTERVAL_S = 1
    MIPS_QOS: int = 2
    UINT32_MAX: int = 0xFFFFFFFF
    MIPS_RECONNECT_INTERVAL_MIN: float = 10
    MIPS_RECONNECT_INTERVAL_MAX: float = 600
    MIPS_FAILURE_WARNING_DELAY: float = 120
    MIPS_FAILURE_WARNING_INTERVAL: float = 1800
    # A connection has to last this long to end an outage
    MIPS_STABLE_DELAY: float = 60
    MIPS_SUB_PATCH: int = 300
    MIPS_SUB_INTERVAL: float = 1
    # A topic that failed this many times is retried at the slow interval
    # instead of being dropped: a dropped topic never delivers events again.
    MIPS_SUB_RETRY_MAX: int = 3
    MIPS_SUB_SLOW_INTERVAL: float = 30
    main_loop: asyncio.AbstractEventLoop
    _logger: Optional[logging.Logger]
    _client_id: str
    _host: str
    _port: int
    _username: Optional[str]
    _password: Optional[str]
    _ca_file: Optional[str]
    _cert_file: Optional[str]
    _key_file: Optional[str]
    # Built here, not by paho's tls_set(), so the client certificate can be
    # loaded again: the stored one is renewed before it expires, and paho
    # reuses its context on every reconnect
    _ssl_context: Optional[ssl.SSLContext]
    # (mtime_ns, size, inode) of the certificate and key files last loaded
    _client_cert_stat: Optional[tuple]

    _mqtt_logger: Optional[logging.Logger]
    _mqtt: Optional[Client]
    _mqtt_client_class: type[Client] = Client
    _mqtt_fd: int
    _mqtt_timer: Optional[asyncio.TimerHandle]
    _mqtt_state: bool

    _event_connect: asyncio.Event
    _event_disconnect: asyncio.Event
    _internal_loop: asyncio.AbstractEventLoop
    _mips_thread: Optional[threading.Thread]
    # Serializes disconnect(): two callers used to close the loop twice
    _mips_disconnect_lock: threading.Lock
    _mips_reconnect_tag: bool
    _mips_reconnect_interval: float
    _mips_reconnect_timer: Optional[asyncio.TimerHandle]
    _mips_failure_since: Optional[float]
    _mips_failure_warned_at: Optional[float]
    _mips_failure_reason: Optional[str]
    _mips_stable_timer: Optional[asyncio.TimerHandle] = None
    _mips_state_sub_map: dict[str, _MipsState]
    _mips_state_sub_map_lock: threading.Lock
    _mips_sub_pending_map: dict[str, int]
    _mips_sub_pending_timer: Optional[asyncio.TimerHandle]
    # Set by deinit. A task that is still renewing the login while its entry
    # is unloaded must not open a connection that nothing closes
    _mips_closed: bool = False

    def __init__(
            self,
            client_id: str,
            host: str,
            port: int,
            username: Optional[str] = None,
            password: Optional[str] = None,
            ca_file: Optional[str] = None,
            cert_file: Optional[str] = None,
            key_file: Optional[str] = None,
            loop: Optional[asyncio.AbstractEventLoop] = None
    ) -> None:
        # MUST run with running loop
        self.main_loop = loop or asyncio.get_running_loop()
        self._logger = None
        self._client_id = client_id
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._ca_file = ca_file
        self._cert_file = cert_file
        self._key_file = key_file
        self._ssl_context = None
        self._client_cert_stat = None

        self._mqtt_logger = None
        self._mqtt_fd = -1
        self._mqtt_timer = None
        self._mqtt_state = False
        self._mqtt = None

        # Mips init
        self._event_connect = asyncio.Event()
        self._event_disconnect = asyncio.Event()
        self._mips_thread = None
        self._mips_disconnect_lock = threading.Lock()
        self._mips_reconnect_tag = False
        self._mips_reconnect_interval = 0
        self._mips_reconnect_timer = None
        self._mips_failure_since = None
        self._mips_failure_warned_at = None
        self._mips_failure_reason = None
        self._mips_state_sub_map = {}
        self._mips_state_sub_map_lock = threading.Lock()
        self._mips_sub_pending_map = {}
        self._mips_sub_pending_timer = None
        # DO NOT start the thread yet. Do that on connect

    @property
    def client_id(self) -> str:
        return self._client_id

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @final
    @property
    def mips_failure_reason(self) -> Optional[str]:
        """Why connecting fails, until the next successful connect."""
        return self._mips_failure_reason

    @final
    @property
    def mips_state(self) -> bool:
        """mips connect state.

        Returns:
            bool: True: connected, False: disconnected
        """
        if self._mqtt:
            return self._mqtt.is_connected()
        return False

    def connect(self, thread_name: Optional[str] = None) -> None:
        """mips connect."""
        # Start mips thread
        if self._mips_thread or self._mips_closed:
            return
        self._internal_loop = asyncio.new_event_loop()
        self._mips_thread = threading.Thread(target=self.__mips_loop_thread)
        self._mips_thread.daemon = True
        self._mips_thread.name = (
            self._client_id if thread_name is None else thread_name)
        self._mips_thread.start()

    async def connect_async(self) -> None:
        """mips connect async."""
        self.connect()
        await self._event_connect.wait()

    def disconnect(self) -> None:
        """mips disconnect.

        Safe to call from several threads at once (disconnect_async runs it
        in the executor): the first caller stops the thread and closes the
        loop, the others wait for it and return. Two callers used to close
        the loop twice, and the second failed with AttributeError.
        """
        with self._mips_disconnect_lock:
            if not self._mips_thread:
                return
            self._internal_loop.call_soon_threadsafe(self.__mips_disconnect)
            self._mips_thread.join()
            self._mips_thread = None
            self._internal_loop.close()

    async def disconnect_async(self) -> None:
        """mips disconnect, without blocking the event loop.

        disconnect() joins the MQTT thread, which may be in the middle of a
        blocking connect (DNS, TCP, TLS handshake): run it in the executor.
        """
        await asyncio.get_running_loop().run_in_executor(None, self.disconnect)

    @final
    def deinit(self) -> None:
        self._mips_closed = True
        self.disconnect()

        self._logger = None
        self._username = None
        self._password = None
        self._ca_file = None
        self._cert_file = None
        self._key_file = None
        self._mqtt_logger = None
        with self._mips_state_sub_map_lock:
            self._mips_state_sub_map.clear()
        self._mips_sub_pending_map.clear()
        self._mips_sub_pending_timer = None

    @final
    async def deinit_async(self) -> None:
        self._mips_closed = True
        await self.disconnect_async()

        self._logger = None
        self._username = None
        self._password = None
        self._ca_file = None
        self._cert_file = None
        self._key_file = None
        self._mqtt_logger = None
        with self._mips_state_sub_map_lock:
            self._mips_state_sub_map.clear()
        self._mips_sub_pending_map.clear()
        self._mips_sub_pending_timer = None

    def update_mqtt_password(self, password: str) -> None:
        self._password = password
        if self._mqtt:
            self._mqtt.username_pw_set(
                username=self._username, password=self._password)

    def log_debug(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.debug(f'{self._client_id}, '+msg, *args, **kwargs)

    def log_info(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.info(f'{self._client_id}, '+msg, *args, **kwargs)

    def log_warning(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.warning(f'{self._client_id}, '+msg, *args, **kwargs)

    def log_error(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.error(f'{self._client_id}, '+msg, *args, **kwargs)

    def enable_logger(self, logger: Optional[logging.Logger] = None) -> None:
        self._logger = logger

    def enable_mqtt_logger(
        self, logger: Optional[logging.Logger] = None
    ) -> None:
        self._mqtt_logger = logger
        if self._mqtt:
            if logger:
                self._mqtt.enable_logger(logger=logger)
            else:
                self._mqtt.disable_logger()

    @final
    def sub_mips_state(
        self, key: str, handler: Callable[[str, bool], Coroutine]
    ) -> bool:
        """Subscribe mips state.
        NOTICE: callback to main loop thread
        This will be called before the client is connected.
        So use mutex instead of IPC.
        """
        if isinstance(key, str) is False or handler is None:
            raise MIoTMipsError('invalid params')
        state = _MipsState(key=key, handler=handler)
        with self._mips_state_sub_map_lock:
            self._mips_state_sub_map[key] = state
        self.log_debug(f'mips register mips state, {key}')
        return True

    @final
    def unsub_mips_state(self, key: str) -> bool:
        """Unsubscribe mips state."""
        if isinstance(key, str) is False:
            raise MIoTMipsError('invalid params')
        with self._mips_state_sub_map_lock:
            # deinit clears the map; unsubscribing afterwards is harmless
            self._mips_state_sub_map.pop(key, None)
        self.log_debug(f'mips unregister mips state, {key}')
        return True

    @abstractmethod
    def sub_prop(
        self,
        did: str,
        handler: Callable[[dict, Any], None],
        siid: Optional[int] = None,
        piid: Optional[int] = None,
        handler_ctx: Any = None
    ) -> bool:        ...

    @abstractmethod
    def unsub_prop(
        self,
        did: str,
        siid: Optional[int] = None,
        piid: Optional[int] = None
    ) -> bool:        ...

    @abstractmethod
    def sub_event(
        self,
        did: str,
        handler: Callable[[dict, Any], None],
        siid: Optional[int] = None,
        eiid: Optional[int] = None,
        handler_ctx: Any = None
    ) -> bool:        ...

    @abstractmethod
    def unsub_event(
        self,
        did: str,
        siid: Optional[int] = None,
        eiid: Optional[int] = None
    ) -> bool:        ...

    @abstractmethod
    async def get_dev_list_async(
        self,
        payload: Optional[str] = None,
        timeout_ms: int = 10000
    ) -> dict[str, dict]:        ...

    @abstractmethod
    async def get_prop_async(
        self, did: str, siid: int, piid: int, timeout_ms: int = 10000
    ) -> Any:        ...

    @abstractmethod
    async def set_prop_async(
        self, did: str, siid: int, piid: int, value: Any,
        timeout_ms: int = 10000, props: dict = None, max_val: int = 100
    ) -> dict:        ...

    @abstractmethod
    async def action_async(
        self, did: str, siid: int, aiid: int, in_list: list,
        timeout_ms: int = 10000
    ) -> dict:        ...

    @abstractmethod
    def _on_mips_message(self, topic: str, payload: bytes) -> None: ...

    @abstractmethod
    def _on_mips_connect(
            self, rc: ReasonCode, props: Optional[Properties]) -> None: ...

    @abstractmethod
    def _on_mips_disconnect(
            self, rc: ReasonCode, props: Optional[Properties]) -> None: ...

    @final
    def _mips_sub_internal(self, topic: str) -> None:
        """mips subscribe.
        NOTICE: Internal function, only mips threads are allowed to call
        """
        self.__thread_check()
        if not self._mqtt or not self._mqtt.is_connected():
            # The topic is subscribed again by _on_mips_connect
            self.log_debug(f'mips sub when not connected, {topic}')
            return

        if topic not in self._mips_sub_pending_map:
            self._mips_sub_pending_map[topic] = 0
        if not self._mips_sub_pending_timer:
            self._mips_sub_pending_timer = self._internal_loop.call_later(
                0.01, self.__mips_sub_internal_pending_handler, topic)

    @final
    def _mips_unsub_internal(self, topic: str) -> None:
        """mips unsubscribe.
        NOTICE: Internal function, only mips threads are allowed to call
        """
        self.__thread_check()
        # Do not subscribe a topic after this that still waits for its turn
        self._mips_sub_pending_map.pop(topic, None)
        if not self._mqtt or not self._mqtt.is_connected():
            self.log_debug(f'mips unsub when not connected, {topic}')
            return
        try:
            result, mid = self._mqtt.unsubscribe(topic=topic)
            if (result == MQTT_ERR_SUCCESS) or (result == MQTT_ERR_NO_CONN):
                self.log_debug(
                    f'mips unsub internal success, {result}, {mid}, {topic}')
                return
            self.log_error(
                f'mips unsub internal error, {result}, {mid}, {topic}')
        except Exception as err:  # pylint: disable=broad-exception-caught
            # Catch all exception
            self.log_error(f'mips unsub internal error, {topic}, {err}')

    @final
    def _mips_publish_internal(
        self, topic: str, payload: str | bytes,
        wait_for_publish: bool = False, timeout_ms: int = 10000
    ) -> bool:
        """mips publish message.
        NOTICE: Internal function, only mips threads are allowed to call

        """
        self.__thread_check()
        if not self._mqtt or not self._mqtt.is_connected():
            return False
        try:
            handle = self._mqtt.publish(
                topic=topic, payload=payload, qos=self.MIPS_QOS)
            # self.log_debug(f'_mips_publish_internal, {topic}, {payload}')
            if wait_for_publish is True:
                handle.wait_for_publish(timeout_ms/1000.0)
            return True
        except Exception as err:  # pylint: disable=broad-exception-caught
            # Catch other exception
            self.log_error(f'mips publish internal error, {err}')
        return False

    def __thread_check(self) -> None:
        if threading.current_thread() is not self._mips_thread:
            raise MIoTMipsError('illegal call')

    def __mqtt_read_handler(self) -> None:
        self.__mqtt_loop_handler()

    def __mqtt_write_handler(self) -> None:
        if self._mqtt_fd != -1:
            self._internal_loop.remove_writer(self._mqtt_fd)
        self.__mqtt_loop_handler()

    def __mqtt_timer_handler(self) -> None:
        self.__mqtt_loop_handler()
        if self._mqtt and self._mqtt_fd != -1:
            self._mqtt_timer = self._internal_loop.call_later(
                self.MQTT_INTERVAL_S, self.__mqtt_timer_handler)

    def __mqtt_loop_handler(self) -> None:
        try:
            # If the main loop is closed, stop the internal loop immediately
            if self.main_loop.is_closed():
                self.log_debug(
                    'The main loop is closed, stop the internal loop.')
                if not self._internal_loop.is_closed():
                    self._internal_loop.stop()
                return
            if self._mqtt and self._mqtt_fd != -1:
                self._mqtt.loop_read()
            if self._mqtt and self._mqtt_fd != -1:
                self._mqtt.loop_write()
            if self._mqtt and self._mqtt_fd != -1:
                self._mqtt.loop_misc()
            if (self._mqtt and self._mqtt_fd != -1
                    and self._mqtt.socket() is None):
                self.__mips_recover_lost_socket()
                return
            if (self._mqtt and self._mqtt_fd != -1
                    and self._mqtt.want_write()):
                self._internal_loop.add_writer(
                    self._mqtt_fd, self.__mqtt_write_handler)
        except Exception as err:  # pylint: disable=broad-exception-caught
            # Catch all exception. Do not re-raise: this runs as a loop
            # callback, so the loop would only log it again as
            # 'Exception in callback'. __mips_try_reconnect() recovers.
            self.log_error(f'__mqtt_loop_handler, {err}')

    def __mips_loop_thread(self) -> None:
        self.log_info('mips_loop_thread start')
        self._mqtt = self._mqtt_client_class(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=self._client_id, protocol=MQTTv5)
        if self._mqtt_logger:
            self._mqtt.enable_logger(logger=self._mqtt_logger)
        self._mqtt.on_log = self.__on_mqtt_log
        # Set mqtt config
        if self._username:
            self._mqtt.username_pw_set(
                username=self._username, password=self._password)
        if (
            self._ca_file
            and self._cert_file
            and self._key_file
        ):
            # Same settings as tls_set(PROTOCOL_TLS_CLIENT, ca, cert, key)
            self._ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self._ssl_context.verify_mode = ssl.CERT_REQUIRED
            self._ssl_context.load_verify_locations(self._ca_file)
            self.__load_client_cert()
            self._mqtt.tls_set_context(self._ssl_context)
            self._mqtt.tls_insecure_set(True)
        else:
            self._mqtt.tls_set(tls_version=ssl.PROTOCOL_TLS_CLIENT)
            self._mqtt.tls_insecure_set(False)
        self._mqtt.on_connect = self.__on_connect
        self._mqtt.on_connect_fail = self.__on_connect_failed
        self._mqtt.on_disconnect = self.__on_disconnect
        self._mqtt.on_message = self.__on_message
        # Connect to mips
        self.__mips_start_connect_tries()
        # Run event loop
        self._internal_loop.run_forever()
        self.log_info('mips_loop_thread exit!')

    def __on_mqtt_log(
        self, client: Client, user_data: Any, level: int, buf: str
    ) -> None:
        if level == MQTT_LOG_ERR and buf.startswith(_MQTT_SOCKET_ERRORS):
            # A lost connection, for example a gateway that restarts or
            # rejects the TLS handshake. paho logged it at ERROR on every
            # retry. It is retried, and a lasting outage is warned about
            # with this reason.
            self.log_debug(f'mqtt {buf}')
            self._mips_failure_reason = buf.split(': ', 1)[1]
            return
        level_std = LOGGING_LEVEL[level]
        if _PAHO_LOGGER.isEnabledFor(level_std):
            _PAHO_LOGGER.log(level_std, buf)

    def __on_connect(
        self, client: Client, user_data: Any, flags: ConnectFlags,
        reason: ReasonCode, props: Optional[Properties]
    ) -> None:
        if reason.is_failure:
            # The broker refused the connection (for example "Not
            # authorized"); paho reports the disconnect next, which retries.
            # Keep the reason for the warning of a lasting outage.
            self.log_debug(f'mips connect refused, {reason}')
            self._mips_failure_reason = str(reason)
            return
        if not self._mqtt:
            _LOGGER.error('__on_connect, but mqtt is None')
            return
        if not self._mqtt.is_connected():
            _LOGGER.error('__on_connect, but mqtt is disconnected')
            return
        log = (self.log_info if self._mips_failure_since is None
               else self.log_debug)
        log(f'mips connect, {flags}, {reason}, {props}')
        # A broker can accept every connection and close it a few seconds
        # later. The next try still comes soon, but only a connection that
        # lasts ends the outage, or this would go on without a warning
        self._mips_reconnect_interval = 0
        self._mips_stable_timer = self._internal_loop.call_later(
            self.MIPS_STABLE_DELAY, self.__reset_reconnect_time)
        self._mqtt_state = True
        self._internal_loop.call_soon(
            self._on_mips_connect, reason, props)
        with self._mips_state_sub_map_lock:
            for item in self._mips_state_sub_map.values():
                if item.handler is None:
                    continue
                self.main_loop.call_soon_threadsafe(
                    self.main_loop.create_task,
                    item.handler(item.key, True))
        # Resolve future
        self.main_loop.call_soon_threadsafe(
            self._event_connect.set)
        self.main_loop.call_soon_threadsafe(
            self._event_disconnect.clear)

    def __on_connect_failed(self, client: Client, user_data: Any) -> None:
        self.log_debug('mips connect failed')
        # Try to reconnect
        self.__mips_try_reconnect()

    def __on_disconnect(
        self, client: Client, user_data: Any, flags: DisconnectFlags,
        reason: ReasonCode, props: Optional[Properties]
    ) -> None:
        if flags.is_disconnect_packet_from_server:
            # paho 2.1 drops a reason code that comes without properties
            # and reports a normal disconnection
            self._mips_failure_reason = (
                str(reason) if reason.is_failure
                else 'disconnected by the broker')
        elif reason.is_failure and self._mips_failure_reason is None:
            # The connection ended without an error or a word from the
            # broker. Say so, or the warning of a lasting outage has no
            # reason at all
            if str(reason) == _MQTT_NO_ANSWER:
                self._mips_failure_reason = (
                    'the broker stopped answering' if self._mqtt_state
                    else 'the broker did not answer the login')
            else:
                self._mips_failure_reason = (
                    'connection lost' if self._mqtt_state
                    else 'connection lost during the login')
        if self._mqtt_state:
            # The reason comes from the broker's DISCONNECT packet, or from
            # paho for a loss on the client side ("Unspecified error" for no
            # connection or a lost connection, "Keep alive timeout").
            # Transient losses are retried quietly; a lasting outage is
            # reported by __mips_try_reconnect.
            if reason.value == 0:
                log = self.log_info
            elif str(reason) in _MQTT_AUTH_REASONS:
                log = self.log_warning
            elif not flags.is_disconnect_packet_from_server:
                log = self.log_debug
            else:
                log = self.log_info
            log(f'mips disconnect, {reason}, {props}')
            self._mqtt_state = False
            self.__cancel_stable_timer()
            if self._mqtt_timer:
                self._mqtt_timer.cancel()
                self._mqtt_timer = None
            if self._mqtt_fd != -1:
                self._internal_loop.remove_reader(self._mqtt_fd)
                self._internal_loop.remove_writer(self._mqtt_fd)
                self._mqtt_fd = -1
            # Clear retry sub
            if self._mips_sub_pending_timer:
                self._mips_sub_pending_timer.cancel()
                self._mips_sub_pending_timer = None
            self._mips_sub_pending_map = {}
            self._internal_loop.call_soon(
                self._on_mips_disconnect, reason, props)
            # Call state sub handler
            with self._mips_state_sub_map_lock:
                for item in self._mips_state_sub_map.values():
                    if item.handler is None:
                        continue
                    self.main_loop.call_soon_threadsafe(
                        self.main_loop.create_task,
                        item.handler(item.key, False))

        # Try to reconnect
        self.__mips_try_reconnect()
        # Set event
        self.main_loop.call_soon_threadsafe(
            self._event_disconnect.set)
        self.main_loop.call_soon_threadsafe(
            self._event_connect.clear)

    def __on_message(
        self,
        client: Client,
        user_data: Any,
        msg: MQTTMessage
    ) -> None:
        self._on_mips_message(topic=msg.topic, payload=msg.payload)

    def __mips_recover_lost_socket(self) -> None:
        """Reconnect when paho dropped its socket without a disconnect.

        paho 2.x can close its socket while is_connected() stays True and
        on_disconnect is not handled. loop_read(), loop_misc() and
        subscribe() then only return MQTT_ERR_NO_CONN, so nothing would
        reconnect and every subscription would be lost until a reload.
        """
        if self._mips_reconnect_timer:
            # A reconnect is already scheduled
            return
        self.log_info('mips socket lost without a disconnect, reconnecting')
        if self._mqtt_timer:
            self._mqtt_timer.cancel()
            self._mqtt_timer = None
        if self._mqtt_fd != -1:
            self._internal_loop.remove_reader(self._mqtt_fd)
            self._internal_loop.remove_writer(self._mqtt_fd)
            self._mqtt_fd = -1
        self.__on_disconnect(
            self._mqtt, None, DisconnectFlags(False),
            ReasonCode(PacketTypes.DISCONNECT, 'Unspecified error'), None)

    def __mips_sub_internal_pending_handler(self, ctx: Any) -> None:
        # The handle has fired. Clear it first, so that _mips_sub_internal
        # schedules this handler again whatever happens below.
        self._mips_sub_pending_timer = None
        if not self._mqtt or not self._mqtt.is_connected():
            # _on_mips_connect subscribes every topic again on reconnect
            self.log_debug('mips sub internal pending, but mqtt disconnected')
            return
        pending = self._mips_sub_pending_map
        subbed_count = 0
        for topic in list(pending):
            if subbed_count >= self.MIPS_SUB_PATCH:
                break
            count = pending.get(topic)
            if count is None:
                continue
            subbed_count += 1
            result = mid = None
            try:
                result, mid = self._mqtt.subscribe(topic, qos=self.MIPS_QOS)
            except Exception as err:  # pylint: disable=broad-exception-caught
                # Catch all exception
                self.log_error(f'mips sub internal error, {topic}. {err}')
            if self._mips_sub_pending_map is not pending:
                # paho ran on_disconnect inside subscribe(), which cleared
                # the pending topics. _on_mips_connect subscribes them again.
                return
            if result == MQTT_ERR_SUCCESS:
                pending.pop(topic, None)
                self.log_debug(f'mips sub internal success, {topic}')
                continue
            if result == MQTT_ERR_NO_CONN:
                # No socket although is_connected() is True. A retry cannot
                # succeed, so do not count it: reconnect instead.
                self.__mips_recover_lost_socket()
                return
            count += 1
            pending[topic] = count
            if count == self.MIPS_SUB_RETRY_MAX:
                self.log_error(
                    f'mips sub internal failed {count} times, retrying every '
                    f'{self.MIPS_SUB_SLOW_INTERVAL}s, {topic}, {result}, {mid}')
            else:
                self.log_debug(
                    f'retry mips sub internal, {count}, {topic}, {result}, '
                    f'{mid}')

        if pending:
            interval = (
                self.MIPS_SUB_INTERVAL
                if any(c < self.MIPS_SUB_RETRY_MAX for c in pending.values())
                else self.MIPS_SUB_SLOW_INTERVAL)
            self._mips_sub_pending_timer = self._internal_loop.call_later(
                interval, self.__mips_sub_internal_pending_handler, None)

    def __client_cert_files_stat(self) -> tuple:
        result = []
        for path in (self._cert_file, self._key_file):
            st = os.stat(path)
            result.append((st.st_mtime_ns, st.st_size, st.st_ino))
        return tuple(result)

    def __load_client_cert(self) -> None:
        """Load the client certificate and key into the TLS context.

        Called at start and before each connect attempt; loads again only
        when the files changed. A renewed certificate used to reach the
        context only on a reload of the integration, so once the old one
        expired, every reconnect got a "certificate expired" alert.
        """
        if not self._ssl_context or not self._cert_file or not self._key_file:
            return
        cert_stat = self.__client_cert_files_stat()
        if cert_stat == self._client_cert_stat:
            return
        self._ssl_context.load_cert_chain(self._cert_file, self._key_file)
        if self._client_cert_stat is not None:
            self.log_info('client certificate changed, loaded again')
        self._client_cert_stat = cert_stat

    def __mips_connect(self) -> None:
        if not self._mqtt:
            _LOGGER.error('__mips_connect, but mqtt is None')
            return
        if self._mips_reconnect_timer:
            self._mips_reconnect_timer.cancel()
            self._mips_reconnect_timer = None
        try:
            # Try clean mqtt fd before mqtt connect
            if self._mqtt_timer:
                self._mqtt_timer.cancel()
                self._mqtt_timer = None
            if self._mqtt_fd != -1:
                self._internal_loop.remove_reader(self._mqtt_fd)
                self._internal_loop.remove_writer(self._mqtt_fd)
                self._mqtt_fd = -1
            # The stored certificate may have been renewed since the last
            # attempt (ssl.SSLError and file errors are OSErrors)
            self.__load_client_cert()
            result = self._mqtt.connect(
                host=self._host, port=self._port,
                clean_start=True, keepalive=MIHOME_MQTT_KEEPALIVE)
            self.log_debug(f'__mips_connect submitted, {result}')
            self._mips_failure_reason = None
        except OSError as error:  # Includes TLS errors and timeouts
            # Reported by __mips_try_reconnect if the outage lasts
            self.log_debug('__mips_connect, connect error, %s', error)
            self._mips_failure_reason = str(error)
            self.__mips_try_reconnect()
            return

        if result == MQTT_ERR_SUCCESS:
            mqtt_sock = self._mqtt.socket()
            if mqtt_sock is None:
                self.log_error(
                    '__mips_connect, connect success, but socket is None')
                self.__mips_try_reconnect()
                return
            self._mqtt_fd = mqtt_sock.fileno()
            self.log_debug(f'__mips_connect, _mqtt_fd, {self._mqtt_fd}')
            self._internal_loop.add_reader(
                self._mqtt_fd, self.__mqtt_read_handler)
            if self._mqtt.want_write():
                self._internal_loop.add_writer(
                    self._mqtt_fd, self.__mqtt_write_handler)
            self._mqtt_timer = self._internal_loop.call_later(
                self.MQTT_INTERVAL_S, self.__mqtt_timer_handler)
        else:
            self.log_error(f'__mips_connect error result, {result}')
            self.__mips_try_reconnect()

    def __mips_try_reconnect(self, immediately: bool = False) -> None:
        if self._mips_reconnect_timer:
            if not immediately:
                return
            self._mips_reconnect_timer.cancel()
            self._mips_reconnect_timer = None
        if not self._mips_reconnect_tag:
            return
        interval: float = 0
        if not immediately:
            interval = self.__get_next_reconnect_time()
            self.log_debug('mips try reconnect after %ss', interval)
            now = self._internal_loop.time()
            if self._mips_failure_since is None:
                self._mips_failure_since = now
            if (now-self._mips_failure_since >= self.MIPS_FAILURE_WARNING_DELAY
                    and (self._mips_failure_warned_at is None
                         or now-self._mips_failure_warned_at
                         >= self.MIPS_FAILURE_WARNING_INTERVAL)):
                reason = (f' ({self._mips_failure_reason})'
                          if self._mips_failure_reason else '')
                if 'CERTIFICATE_EXPIRED' in reason:
                    # A broker also sends this alert when its clock is
                    # wrong, e.g. a central hub gateway after a power cut
                    reason += (', check the clocks of the broker and of '
                               'Home Assistant')
                self.log_warning('mips connection remains unavailable%s; '
                                 'retrying in the background', reason)
                self._mips_failure_warned_at = now
        self._mips_reconnect_timer = self._internal_loop.call_later(
            interval, self.__mips_connect)

    def __mips_start_connect_tries(self) -> None:
        self._mips_reconnect_tag = True
        self.__mips_try_reconnect(immediately=True)

    def __mips_disconnect(self) -> None:
        self._mips_reconnect_tag = False
        self.__cancel_stable_timer()
        self._mips_failure_since = self._mips_failure_warned_at = None
        self._mips_failure_reason = None
        if self._mips_reconnect_timer:
            self._mips_reconnect_timer.cancel()
            self._mips_reconnect_timer = None
        if self._mqtt_timer:
            self._mqtt_timer.cancel()
            self._mqtt_timer = None
        if self._mqtt_fd != -1:
            self._internal_loop.remove_reader(self._mqtt_fd)
            self._internal_loop.remove_writer(self._mqtt_fd)
            self._mqtt_fd = -1
        # Clear retry sub
        if self._mips_sub_pending_timer:
            self._mips_sub_pending_timer.cancel()
            self._mips_sub_pending_timer = None
        self._mips_sub_pending_map = {}
        if self._mqtt:
            self._mqtt.disconnect()
            self._mqtt = None
        self._internal_loop.stop()

    def __get_next_reconnect_time(self) -> float:
        if self._mips_reconnect_interval < self.MIPS_RECONNECT_INTERVAL_MIN:
            self._mips_reconnect_interval = self.MIPS_RECONNECT_INTERVAL_MIN
        else:
            self._mips_reconnect_interval = min(
                self._mips_reconnect_interval*2,
                self.MIPS_RECONNECT_INTERVAL_MAX)
        return self._mips_reconnect_interval

    def __cancel_stable_timer(self) -> None:
        if self._mips_stable_timer:
            self._mips_stable_timer.cancel()
            self._mips_stable_timer = None

    def __reset_reconnect_time(self) -> None:
        self._mips_stable_timer = None
        if self._mips_failure_warned_at is not None:
            self.log_info('mips connection recovered')
        self._mips_failure_since = self._mips_failure_warned_at = None
        self._mips_failure_reason = None
        self._mips_reconnect_interval = 0


class MipsCloudClient(_MipsClient):
    """MIoT Pub/Sub Cloud Client."""
    _mqtt_client_class: type[Client] = _MipsCloudMQTTClient
    # The cloud broker closes the connection when a client sends a burst
    # of SUBSCRIBE packets: about 140 within 0.3 s after connecting were
    # enough (2026-12). Spread them over several seconds instead.
    MIPS_SUB_PATCH: int = 30
    # pylint: disable=unused-argument
    # pylint: disable=inconsistent-quotes
    _msg_matcher: MIoTMatcher

    def __init__(
            self, uuid: str, cloud_server: str, app_id: str,
            token: str, port: int = 8883,
            loop: Optional[asyncio.AbstractEventLoop] = None
    ) -> None:
        self._msg_matcher = MIoTMatcher()
        super().__init__(
            client_id=f'ha.{uuid}',
            host=f'{cloud_server}-{DEFAULT_CLOUD_BROKER_HOST}',
            port=port, username=app_id, password=token, loop=loop)

    @final
    def disconnect(self) -> None:
        super().disconnect()
        self._msg_matcher = MIoTMatcher()

    def update_access_token(self, access_token: str) -> bool:
        if not isinstance(access_token, str):
            raise MIoTMipsError('invalid token')
        self.update_mqtt_password(password=access_token)
        return True

    @staticmethod
    def _get_topic(action: str, did: str, siid: Optional[int],
                   iid: Optional[int]) -> str:
        suffix = '#' if siid is None or iid is None else f'{siid}/{iid}'
        return f'device/{did}/up/{action}/{suffix}'

    def _parse_msg(self, topic: str, payload: str,
                   required_keys: list[str]) -> Optional[dict]:
        try:
            msg: dict = json.loads(payload)
        except json.JSONDecodeError:
            self.log_error(f'_parse_msg, invalid msg, {topic}, {payload}')
            return None
        if not isinstance(msg.get('params', None), dict):
            self.log_error(f'_parse_msg, invalid params, {topic}, {payload}')
            return None
        for key in required_keys:
            if key not in msg['params']:
                self.log_error(f'_parse_msg, missing {key}, {topic}, {payload}')
                return None
        return msg['params']

    @final
    def sub_prop(
        self,
        did: str,
        handler: Callable[[dict, Any], None],
        siid: Optional[int] = None,
        piid: Optional[int] = None,
        handler_ctx: Any = None
    ) -> bool:
        if not isinstance(did, str) or handler is None:
            raise MIoTMipsError('invalid params')

        topic = self._get_topic('properties_changed', did, siid, piid)

        def on_prop_msg(topic: str, payload: str, ctx: Any) -> None:
            params = self._parse_msg(topic, payload, ['siid', 'piid', 'value'])
            if params is None:
                return
            if handler:
                self.log_debug('on properties_changed, %s', payload)
                handler(params, ctx)
        return self.__reg_broadcast_external(
            topic=topic, handler=on_prop_msg, handler_ctx=handler_ctx)

    @final
    def unsub_prop(
        self,
        did: str,
        siid: Optional[int] = None,
        piid: Optional[int] = None
    ) -> bool:
        if not isinstance(did, str):
            raise MIoTMipsError('invalid params')
        topic = self._get_topic('properties_changed', did, siid, piid)
        return self.__unreg_broadcast_external(topic=topic)

    @final
    def sub_event(
        self,
        did: str,
        handler: Callable[[dict, Any], None],
        siid: Optional[int] = None,
        eiid: Optional[int] = None,
        handler_ctx: Any = None
    ) -> bool:
        if not isinstance(did, str) or handler is None:
            raise MIoTMipsError('invalid params')
        topic = self._get_topic('event_occured', did, siid, eiid)

        def on_event_msg(topic: str, payload: str, ctx: Any) -> None:
            params = self._parse_msg(topic, payload,
                                     ['siid', 'eiid', 'arguments'])
            if params is None:
                return
            if handler:
                self.log_debug('on on_event_msg, %s', payload)
                params['from'] = 'cloud'
                handler(params, ctx)
        return self.__reg_broadcast_external(
            topic=topic, handler=on_event_msg, handler_ctx=handler_ctx)

    @final
    def unsub_event(
        self,
        did: str,
        siid: Optional[int] = None,
        eiid: Optional[int] = None
    ) -> bool:
        if not isinstance(did, str):
            raise MIoTMipsError('invalid params')
        topic = self._get_topic('event_occured', did, siid, eiid)
        return self.__unreg_broadcast_external(topic=topic)

    @final
    def sub_device_state(
        self, did: str, handler: Callable[[str, MIoTDeviceState, Any], None],
        handler_ctx: Any = None
    ) -> bool:
        """subscribe online state."""
        if not isinstance(did, str) or handler is None:
            raise MIoTMipsError('invalid params')
        topic: str = f'device/{did}/state/#'

        def on_state_msg(topic: str, payload: str, ctx: Any) -> None:
            try:
                msg: dict = json.loads(payload)
            except json.JSONDecodeError:
                self.log_error(f'on_state_msg, invalid json msg, {payload}')
                return

            # {"device_id":"xxxx","device_name":"Xiaomi Smart Plug 3
            # ","event":"online",
            # "model": "cuco.plug.v3","timestamp":1709001070828,"uid":xxxx}
            if msg is None or 'device_id' not in msg or 'event' not in msg:
                self.log_error(f'on_state_msg, recv unknown msg, {payload}')
                return
            if msg['device_id'] != did:
                self.log_error(
                    f'on_state_msg, err msg, {did}!={msg["device_id"]}')
                return
            if handler:
                self.log_debug('cloud, device state changed, %s', payload)
                handler(
                    did, MIoTDeviceState.ONLINE if msg['event'] == 'online'
                    else MIoTDeviceState.OFFLINE, ctx)

        if did.startswith('blt.') or did.startswith('proxy.'):
            # MIoT cloud may not publish BLE device or proxy gateway child
            # device online/offline state message.
            # Do not subscribe BLE device or proxy gateway child device
            # online/offline state.
            return True
        return self.__reg_broadcast_external(
            topic=topic, handler=on_state_msg, handler_ctx=handler_ctx)

    @final
    def unsub_device_state(self, did: str) -> bool:
        if not isinstance(did, str):
            raise MIoTMipsError('invalid params')
        topic: str = f'device/{did}/state/#'
        return self.__unreg_broadcast_external(topic=topic)

    async def get_dev_list_async(
        self, payload: Optional[str] = None, timeout_ms: int = 10000
    ) -> dict[str, dict]:
        raise NotImplementedError('please call in http client')

    async def get_prop_async(
        self, did: str, siid: int, piid: int,  timeout_ms: int = 10000
    ) -> Any:
        raise NotImplementedError('please call in http client')

    async def set_prop_async(
        self, did: str, siid: int, piid: int, value: Any,
        timeout_ms: int = 10000, props: dict = None, max_val: int = 100
    ) -> dict:
        raise NotImplementedError('please call in http client')

    async def action_async(
        self, did: str, siid: int, aiid: int, in_list: list,
        timeout_ms: int = 10000
    ) -> dict:
        raise NotImplementedError('please call in http client')

    def __reg_broadcast_external(
        self, topic: str, handler: Callable[[str, str, Any], None],
        handler_ctx: Any = None
    ) -> bool:
        self._internal_loop.call_soon_threadsafe(
            self.__reg_broadcast, topic, handler, handler_ctx)
        return True

    def __unreg_broadcast_external(self, topic: str) -> bool:
        self._internal_loop.call_soon_threadsafe(
            self.__unreg_broadcast, topic)
        return True

    def __reg_broadcast(
        self, topic: str, handler: Callable[[str, str, Any], None],
        handler_ctx: Any = None
    ) -> None:
        if not self._msg_matcher.get(topic=topic):
            sub_bc: _MipsBroadcast = _MipsBroadcast(
                topic=topic, handler=handler,
                handler_ctx=handler_ctx)
            self._msg_matcher[topic] = sub_bc
            self._mips_sub_internal(topic=topic)
        else:
            self.log_debug(f'mips cloud re-reg broadcast, {topic}')

    def __unreg_broadcast(self, topic: str) -> None:
        if self._msg_matcher.get(topic=topic):
            del self._msg_matcher[topic]
            self._mips_unsub_internal(topic=topic)

    def _on_mips_connect(
            self, rc: ReasonCode, props: Optional[Properties]) -> None:
        """sub topic."""
        for topic, _ in list(
                self._msg_matcher.iter_all_nodes()):
            self._mips_sub_internal(topic=topic)

    def _on_mips_disconnect(
            self, rc: ReasonCode, props: Optional[Properties]) -> None:
        """unsub topic."""
        pass

    def _on_mips_message(self, topic: str, payload: bytes) -> None:
        """
        NOTICE thread safe, this function will be called at the **mips** thread
        """
        # broadcast
        bc_list: list[_MipsBroadcast] = list(
            self._msg_matcher.iter_match(topic))
        if not bc_list:
            return
        # The message from the cloud is not packed.
        try:
            payload_str: str = payload.decode('utf-8')
        except UnicodeDecodeError as err:
            # Truncate the dump, a misbehaving device may flood the log
            self.log_warning(
                f'on message, drop non-utf-8 payload, {err}, {topic}, '
                f'{payload[:64].hex()}')
            return
        # self.log_debug(f"on broadcast, {topic}, {payload}")
        for item in bc_list or []:
            if item.handler is None:
                continue
            # NOTICE: call threadsafe
            self.main_loop.call_soon_threadsafe(
                item.handler, topic, payload_str, item.handler_ctx)


class MipsLocalClient(_MipsClient):
    """MIoT Pub/Sub Local Client."""
    # pylint: disable=unused-argument
    # pylint: disable=inconsistent-quotes
    MIPS_RECONNECT_INTERVAL_MIN: float = 6
    MIPS_RECONNECT_INTERVAL_MAX: float = 60
    MIPS_SUB_PATCH: int = 1000
    MIPS_SUB_INTERVAL: float = 0.1
    _did: str
    _group_id: str
    _home_name: str
    _mips_seed_id: int
    _reply_topic: str
    _dev_list_change_topic: str
    _request_map: dict[str, _MipsRequest]
    _msg_matcher: MIoTMatcher
    _get_prop_queue: dict[str, list]
    _get_prop_timer: Optional[asyncio.TimerHandle]
    _on_dev_list_changed: Optional[Callable[[Any, list[str]], Coroutine]]

    def __init__(
        self, did: str, host: str, group_id: str,
        ca_file: str, cert_file: str, key_file: str,
        port: int = 8883, home_name: str = '',
        loop: Optional[asyncio.AbstractEventLoop] = None
    ) -> None:
        self._did = did
        self._group_id = group_id
        self._home_name = home_name
        self._mips_seed_id = random.randint(0, self.UINT32_MAX)
        self._reply_topic = f'{did}/reply'
        self._dev_list_change_topic = f'{did}/appMsg/devListChange'
        self._request_map = {}
        self._msg_matcher = MIoTMatcher()
        self._get_prop_queue = {}
        self._get_prop_timer = None
        self._on_dev_list_changed = None

        super().__init__(
            client_id=did, host=host, port=port,
            ca_file=ca_file, cert_file=cert_file, key_file=key_file, loop=loop)

    @property
    def group_id(self) -> str:
        return self._group_id

    def log_debug(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.debug(f'{self._home_name}, '+msg, *args, **kwargs)

    def log_info(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.info(f'{self._home_name}, '+msg, *args, **kwargs)

    def log_error(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.error(f'{self._home_name}, '+msg, *args, **kwargs)

    def log_warning(self, msg, *args, **kwargs) -> None:
        if self._logger:
            self._logger.warning(f'{self._home_name}, '+msg, *args, **kwargs)

    @final
    def connect(self, thread_name: Optional[str] = None) -> None:
        # MIPS local thread name use group_id
        super().connect(self._group_id)

    def __clear_prop_queue(self) -> None:
        """Clear queued property requests on main loop."""
        if self._get_prop_timer:
            self._get_prop_timer.cancel()
            self._get_prop_timer = None
        for items in list(self._get_prop_queue.values()):
            for item in items:
                fut = item.get('fut')
                if fut and not fut.done():
                    fut.set_result(None)
        self._get_prop_queue.clear()

    @final
    def disconnect(self) -> None:
        super().disconnect()
        # The loop has stopped, so _on_mips_disconnect, which answers pending
        # requests, did not run: answer them here or their callers wait forever
        for req in list(self._request_map.values()):
            if req.timer:
                req.timer.cancel()
            if req.on_reply:
                try:
                    req.on_reply(_MIPS_DISCONNECTED_REPLY, req.on_reply_ctx)
                except Exception as err:  # pylint: disable=broad-exception-caught
                    self.log_debug(
                        'error invoking on_reply during disconnect: %s', err)
        self._request_map.clear()
        self._msg_matcher = MIoTMatcher()
        self.main_loop.call_soon_threadsafe(self.__clear_prop_queue)

    @staticmethod
    def _get_topic(action: str, did: str, siid: Optional[int],
                   iid: Optional[int]) -> str:
        suffix = '#' if siid is None or iid is None else f'{siid}.{iid}'
        return f'appMsg/notify/iot/{did}/{action}/{suffix}'

    def _parse_msg(self, topic: str, payload: str,
                   required_keys: list[str]) -> Optional[dict]:
        try:
            msg: dict = json.loads(payload)
        except json.JSONDecodeError:
            self.log_error(f'_parse_msg invalid json, {payload}')
            return None
        if msg is None:
            self.log_info('unknown msg, %s', payload)
            return None
        for key in required_keys:
            if key not in msg:
                self.log_info('unknown msg missing %s, %s', key, payload)
                return None
        return msg

    @final
    def sub_prop(
        self,
        did: str,
        handler: Callable[[dict, Any], None],
        siid: Optional[int] = None,
        piid: Optional[int] = None,
        handler_ctx: Any = None
    ) -> bool:
        topic = self._get_topic('property', did, siid, piid)

        def on_prop_msg(topic: str, payload: str, ctx: Any):
            msg = self._parse_msg(topic, payload,
                                  ['did', 'siid', 'piid', 'value'])
            if msg is None:
                return
            if handler:
                self.log_debug('local, on properties_changed, %s', payload)
                handler(msg, ctx)
        return self.__reg_broadcast_external(
            topic=topic, handler=on_prop_msg, handler_ctx=handler_ctx)

    @final
    def unsub_prop(
        self,
        did: str,
        siid: Optional[int] = None,
        piid: Optional[int] = None
    ) -> bool:
        topic = self._get_topic('property', did, siid, piid)
        return self.__unreg_broadcast_external(topic=topic)

    @final
    def sub_event(
        self,
        did: str,
        handler: Callable[[dict, Any], None],
        siid: Optional[int] = None,
        eiid: Optional[int] = None,
        handler_ctx: Any = None
    ) -> bool:
        topic = self._get_topic('event', did, siid, eiid)

        def on_event_msg(topic: str, payload: str, ctx: Any):
            msg = self._parse_msg(topic, payload, ['did', 'siid', 'eiid'])
            if msg is None:
                return
            if 'arguments' not in msg:
                self.log_info('wrong event msg, %s', payload)
                msg['arguments'] = []
            if handler:
                self.log_debug('local, on event_occurred, %s', payload)
                handler(msg, ctx)
        return self.__reg_broadcast_external(
            topic=topic, handler=on_event_msg, handler_ctx=handler_ctx)

    @final
    def unsub_event(
        self,
        did: str,
        siid: Optional[int] = None,
        eiid: Optional[int] = None
    ) -> bool:
        topic = self._get_topic('event', did, siid, eiid)
        return self.__unreg_broadcast_external(topic=topic)

    @final
    async def get_prop_safe_async(
        self, did: str, siid: int, piid: int, timeout_ms: int = 10000
    ) -> Any:
        self._get_prop_queue.setdefault(did, [])
        fut: asyncio.Future = self.main_loop.create_future()
        self._get_prop_queue[did].append({
            'param': json.dumps({
                'did': did,
                'siid': siid,
                'piid': piid
            }),
            'fut': fut,
            'timeout_ms': timeout_ms
        })
        if self._get_prop_timer is None:
            self._get_prop_timer = self.main_loop.call_later(
                0.1, lambda: self.main_loop.create_task(
                    self.__get_prop_timer_handle()))
        return await fut

    @final
    async def get_prop_async(
        self, did: str, siid: int, piid: int, timeout_ms: int = 10000
    ) -> Any:
        result_obj = await self.__request_async(
            topic='proxy/get',
            payload=json.dumps({
                'did': did,
                'siid': siid,
                'piid': piid
            }),
            timeout_ms=timeout_ms)
        if not isinstance(result_obj, dict) or 'value' not in result_obj:
            return None
        return result_obj['value']

    @final
    async def set_prop_async(
        self, did: str, siid: int, piid: int, value: Any,
        timeout_ms: int = 10000, props: dict = None, max_val: int = 100
    ) -> dict:
        payload_obj: dict = {
            'did': did,
            'rpc': {
                'id': self.__gen_mips_id,
                'method': 'set_properties',
                'params': [{
                    'did': did,
                    'siid': siid,
                    'piid': piid,
                    'value': value
                }]
            }
        }
        result_obj = await self.__request_async(
            topic='proxy/rpcReq',
            payload=json.dumps(payload_obj),
            timeout_ms=timeout_ms)
        if result_obj:
            if (
                'result' in result_obj
                and len(result_obj['result']) == 1
                and 'did' in result_obj['result'][0]
                and result_obj['result'][0]['did'] == did
                and 'code' in result_obj['result'][0]
            ):
                return result_obj['result'][0]
            if 'error' in result_obj:
                return result_obj['error']
        return {
            'code': MIoTErrorCode.CODE_INTERNAL_ERROR.value,
            'message': f'Invalid result: {result_obj}'}

    @final
    async def action_async(
        self, did: str, siid: int, aiid: int, in_list: list,
        timeout_ms: int = 10000
    ) -> dict:
        payload_obj: dict = {
            'did': did,
            'rpc': {
                'id': self.__gen_mips_id,
                'method': 'action',
                'params': {
                    'did': did,
                    'siid': siid,
                    'aiid': aiid,
                    'in': in_list
                }
            }
        }
        result_obj = await self.__request_async(
            topic='proxy/rpcReq', payload=json.dumps(payload_obj),
            timeout_ms=timeout_ms)
        if result_obj:
            if 'result' in result_obj and 'code' in result_obj['result']:
                return result_obj['result']
            if 'error' in result_obj:
                return result_obj['error']
        return {
            'code': MIoTErrorCode.CODE_INTERNAL_ERROR.value,
            'message': f'Invalid result: {result_obj}'}

    @final
    async def get_dev_list_async(
        self, payload: Optional[str] = None, timeout_ms: int = 10000
    ) -> dict[str, dict]:
        result_obj = await self.__request_async(
            topic='proxy/getDevList', payload=payload or '{}',
            timeout_ms=timeout_ms)
        if not result_obj:
            raise MIoTMipsError('empty response from gateway')
        if isinstance(result_obj, dict):
            if 'error' in result_obj:
                err = result_obj['error']
                if isinstance(err, dict):
                    err_code = err.get('code')
                    err_msg = err.get('message', 'unknown error')
                    if err_code == -10006:
                        raise MIoTMipsError(f'request timeout ({timeout_ms}ms)')
                    if err_code == MIoTErrorCode.CODE_UNAVAILABLE.value:
                        # Answered while the connection was torn down
                        raise MIoTMipsError(
                            f'gateway error ({err_code}): {err_msg}',
                            MIoTErrorCode.CODE_UNAVAILABLE)
                    raise MIoTMipsError(
                        f'gateway error ({err_code}): {err_msg}')
                raise MIoTMipsError(f'gateway error: {err}')
            if 'code' in result_obj and result_obj['code'] != 0:
                raise MIoTMipsError(
                    f"gateway error ({result_obj['code']}): "
                    f"{result_obj.get('message', 'unknown error')}"
                )

        dev_list = result_obj.get('devList') if isinstance(result_obj,
                                                           dict) else None
        if dev_list is None and isinstance(result_obj, dict) and isinstance(
                result_obj.get('result'), dict):
            dev_list = result_obj['result'].get('devList')

        if not isinstance(dev_list, dict):
            raise MIoTMipsError(
                f"invalid result (devList missing or invalid): {result_obj}")

        device_list = {}
        for did, info in dev_list.items():
            name: str = info.get('name', None)
            urn: str = info.get('urn', None)
            model: str = info.get('model', None)
            if model in UNSUPPORTED_MODELS:
                self.log_info(f'unsupported model, {model}, {did}')
                continue
            if name is None or urn is None or model is None:
                self.log_error(f'invalid device info, {did}, {info}')
                continue
            device_list[did] = {
                'did': did,
                'online': info.get('online', False),
                'specv2_access': info.get('specV2Access', False),
                'push_available': info.get('pushAvailable', False)
            }
        return device_list

    @final
    async def get_action_group_list_async(
        self, timeout_ms: int = 10000
    ) -> list[str]:
        result_obj = await self.__request_async(
            topic='proxy/getMijiaActionGroupList',
            payload='{}',
            timeout_ms=timeout_ms)
        if not result_obj:
            raise MIoTMipsError('empty response from gateway')
        if isinstance(result_obj, dict):
            if 'error' in result_obj:
                err = result_obj['error']
                if isinstance(err, dict) and err.get('code') == -10006:
                    raise MIoTMipsError(f'request timeout ({timeout_ms}ms)')
                raise MIoTMipsError(f'gateway error: {err}')
            if 'code' in result_obj and result_obj['code'] != 0:
                raise MIoTMipsError(
                    f"gateway error ({result_obj['code']}): "
                    f"{result_obj.get('message', 'unknown error')}"
                )
        if not isinstance(result_obj,
                          dict) or 'result' not in result_obj or not isinstance(
                              result_obj['result'], list):
            raise MIoTMipsError(f"invalid result: {result_obj}")
        return result_obj['result']

    @final
    async def exec_action_group_list_async(
        self, ag_id: str, timeout_ms: int = 10000
    ) -> dict:
        result_obj = await self.__request_async(
            topic='proxy/execMijiaActionGroup',
            payload=f'{{"id":"{ag_id}"}}',
            timeout_ms=timeout_ms)
        if result_obj:
            if 'result' in result_obj:
                return result_obj['result']
            if 'error' in result_obj:
                return result_obj['error']
        return {
            'code': MIoTErrorCode.CODE_MIPS_INVALID_RESULT.value,
            'message': f'invalid result: {result_obj}'}

    @final
    @property
    def on_dev_list_changed(
        self
    ) -> Optional[Callable[[Any, list[str]], Coroutine]]:
        return self._on_dev_list_changed

    @final
    @on_dev_list_changed.setter
    def on_dev_list_changed(
        self, func: Optional[Callable[[Any, list[str]], Coroutine]]
    ) -> None:
        """run in main loop."""
        self._on_dev_list_changed = func

    def __request(
            self, topic: str, payload: str,
            on_reply: Callable[[str, Any], None],
            on_reply_ctx: Any = None, timeout_ms: int = 10000
    ) -> None:
        req = _MipsRequest(
            mid=self.__gen_mips_id,
            on_reply=on_reply,
            on_reply_ctx=on_reply_ctx,
            timer=None)
        pub_topic: str = f'master/{topic}'
        result = self.__mips_publish(
            topic=pub_topic, payload=payload, mid=req.mid,
            ret_topic=self._reply_topic)
        self.log_debug(
            f'mips local call api, {result}, {req.mid}, {pub_topic}, '
            f'{payload}')

        def on_request_timeout(req: _MipsRequest):
            self.log_debug(
                f'on mips request timeout, {req.mid}, {pub_topic}'
                f', {payload}')
            self._request_map.pop(str(req.mid), None)
            req.on_reply(
                '{"error":{"code":-10006, "message":"timeout"}}',
                req.on_reply_ctx)
        req.timer = self._internal_loop.call_later(
            timeout_ms/1000, on_request_timeout, req)
        self._request_map[str(req.mid)] = req

    def __reg_broadcast(
        self, topic: str, handler: Callable[[str, str, Any], None],
        handler_ctx: Any
    ) -> None:
        sub_topic: str = f'{self._did}/{topic}'
        if not self._msg_matcher.get(sub_topic):
            sub_bc: _MipsBroadcast = _MipsBroadcast(
                topic=sub_topic, handler=handler,
                handler_ctx=handler_ctx)
            self._msg_matcher[sub_topic] = sub_bc
            self._mips_sub_internal(topic=f'master/{topic}')
        else:
            self.log_debug(f'mips re-reg broadcast, {sub_topic}')

    def __unreg_broadcast(self, topic) -> None:
        # Central hub gateway needs to add prefix
        unsub_topic: str = f'{self._did}/{topic}'
        if self._msg_matcher.get(unsub_topic):
            del self._msg_matcher[unsub_topic]
            self._mips_unsub_internal(
                topic=re.sub(f'^{self._did}', 'master', unsub_topic))

    @final
    def _on_mips_connect(
            self, rc: ReasonCode, props: Optional[Properties]) -> None:
        self.log_debug('__on_mips_connect_handler')
        # Sub did/#, include reply topic
        self._mips_sub_internal(f'{self._did}/#')
        # Sub device list change
        self._mips_sub_internal('master/appMsg/devListChange')
        # Do not need to subscribe api topics, for they are covered by did/#
        # Sub api topic.
        # Sub broadcast topic
        for topic, _ in list(self._msg_matcher.iter_all_nodes()):
            self._mips_sub_internal(
                topic=re.sub(f'^{self._did}', 'master', topic))

    @final
    def _on_mips_disconnect(
            self, rc: ReasonCode, props: Optional[Properties]) -> None:
        self.log_debug(f'mips local disconnect cleanup, {rc}, {props}')
        for req in list(self._request_map.values()):
            if req.timer:
                req.timer.cancel()
            if req.on_reply:
                try:
                    req.on_reply(
                        _MIPS_DISCONNECTED_REPLY, req.on_reply_ctx)
                except Exception as err:  # pylint: disable=broad-exception-caught
                    self.log_debug(
                        'error invoking on_reply during disconnect: %s', err)
        self._request_map.clear()
        self.main_loop.call_soon_threadsafe(self.__clear_prop_queue)

    @final
    def _on_mips_message(self, topic: str, payload: bytes) -> None:
        mips_msg: _MipsMessage = _MipsMessage.unpack(payload)
        # Reply
        if topic == self._reply_topic:
            self.log_debug(f'on request reply, {mips_msg}')
            req: Optional[_MipsRequest] = self._request_map.pop(
                str(mips_msg.mid), None)
            if req:
                # Cancel timer
                if req.timer:
                    req.timer.cancel()
                if req.on_reply:
                    self.main_loop.call_soon_threadsafe(
                        req.on_reply, mips_msg.payload or '{}',
                        req.on_reply_ctx)
            return
        # Broadcast
        bc_list: list[_MipsBroadcast] = list(self._msg_matcher.iter_match(
            topic=topic))
        if bc_list:
            self.log_debug(f'on broadcast, {topic}, {mips_msg}')
            for item in bc_list or []:
                if item.handler is None:
                    continue
                self.main_loop.call_soon_threadsafe(
                    item.handler, topic[topic.find('/')+1:],
                    mips_msg.payload or '{}', item.handler_ctx)
            return
        # Device list change
        if topic == self._dev_list_change_topic:
            if mips_msg.payload is None:
                self.log_error('devListChange msg is None')
                return
            # Optimized: Guard JSON parsing to prevent crashes
            try:
                payload_obj: dict = json.loads(mips_msg.payload)
                dev_list = payload_obj.get('devList', None)
            except json.JSONDecodeError:
                self.log_error(
                    f'devListChange msg is not valid JSON: {mips_msg.payload}')
                return

            if not isinstance(dev_list, list) or not dev_list:
                _LOGGER.error(
                    'unknown devListChange msg, %s', mips_msg.payload)
                return
            if self._on_dev_list_changed:
                self.main_loop.call_soon_threadsafe(
                    self.main_loop.create_task,
                    self._on_dev_list_changed(self, dev_list))
            return

        self.log_debug(
            f'mips local client, recv unknown msg, {topic} -> {mips_msg}')

    @property
    def __gen_mips_id(self) -> int:
        mips_id: int = self._mips_seed_id
        self._mips_seed_id = int((self._mips_seed_id+1) % self.UINT32_MAX)
        return mips_id

    def __mips_publish(
        self,
        topic: str,
        payload: str,
        mid: Optional[int] = None,
        ret_topic: Optional[str] = None,
        wait_for_publish: bool = False,
        timeout_ms: int = 10000
    ) -> bool:
        mips_msg: bytes = _MipsMessage.pack(
            mid=mid or self.__gen_mips_id, payload=payload,
            msg_from='local', ret_topic=ret_topic)
        return self._mips_publish_internal(
            topic=topic.strip(), payload=mips_msg,
            wait_for_publish=wait_for_publish, timeout_ms=timeout_ms)

    def __request_external(
            self, topic: str, payload: str,
            on_reply: Callable[[str, Any], None],
            on_reply_ctx: Any = None, timeout_ms: int = 10000
    ) -> bool:
        if topic is None or payload is None or on_reply is None:
            raise MIoTMipsError('invalid params')
        self._internal_loop.call_soon_threadsafe(
            self.__request, topic, payload, on_reply, on_reply_ctx, timeout_ms)
        return True

    def __reg_broadcast_external(
        self, topic: str, handler: Callable[[str, str, Any], None],
        handler_ctx: Any
    ) -> bool:
        self._internal_loop.call_soon_threadsafe(
            self.__reg_broadcast,
            topic, handler, handler_ctx)
        return True

    def __unreg_broadcast_external(self, topic) -> bool:
        self._internal_loop.call_soon_threadsafe(
            self.__unreg_broadcast, topic)
        return True

    @final
    async def __request_async(
        self, topic: str, payload: str, timeout_ms: int = 10000
    ) -> dict:
        fut_handler: asyncio.Future = self.main_loop.create_future()

        def on_msg_reply(payload: str, ctx: Any):
            fut: asyncio.Future = ctx
            if fut and not fut.done():
                self.main_loop.call_soon_threadsafe(
                    lambda f=fut, p=payload: f.set_result(p)
                    if not f.done() else None)
        if not self.__request_external(
                topic=topic,
                payload=payload,
                on_reply=on_msg_reply,
                on_reply_ctx=fut_handler,
                timeout_ms=timeout_ms):
            # Request error
            if not fut_handler.done():
                fut_handler.set_result('internal request error')

        try:
            # The internal timeout answers first; this one only guards against
            # a request that was dropped (e.g. the internal loop stopped)
            result = await asyncio.wait_for(
                fut_handler, timeout_ms / 1000 + _REQUEST_TIMEOUT_MARGIN)
        except TimeoutError:
            result = '{"error":{"code":-10006, "message":"timeout"}}'
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            return {
                'code': MIoTErrorCode.CODE_MIPS_INVALID_RESULT.value,
                'message': f'Error: {result}'}

    # Optimized: Resolve serial blocking using concurrent processing to improve
    # performance
    async def __get_prop_timer_handle(self) -> None:
        async def _fetch_and_set(did_key: str, req_item: dict) -> None:
            _LOGGER.debug('get prop, %s, %s', did_key, req_item)
            res = await self.__request_async(
                topic='proxy/get',
                payload=req_item['param'],
                timeout_ms=req_item['timeout_ms'])
            if res is None or 'value' not in res:
                if not req_item['fut'].done():
                    req_item['fut'].set_result(None)
            else:
                if not req_item['fut'].done():
                    req_item['fut'].set_result(res['value'])

        tasks = []
        for did in list(self._get_prop_queue.keys()):
            if not self._get_prop_queue[did]:
                self._get_prop_queue.pop(did, None)
                continue
            item = self._get_prop_queue[did].pop()
            tasks.append(_fetch_and_set(did, item))
            # If empty, remove directly to prevent idle looping
            if not self._get_prop_queue[did]:
                self._get_prop_queue.pop(did, None)

        if tasks:
            await asyncio.gather(*tasks)

        if self._get_prop_queue:
            self._get_prop_timer = self.main_loop.call_later(
                0.1, lambda: self.main_loop.create_task(
                    self.__get_prop_timer_handle()))
        else:
            self._get_prop_timer = None
