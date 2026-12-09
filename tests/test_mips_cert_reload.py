"""A renewed client certificate reaches the central hub gateway connection.

The stored user certificate is renewed a few days before it expires, but
paho builds its TLS context once and reuses it on every reconnect. Once the
old certificate expired, the gateway answered each reconnect with a
"certificate expired" alert until the integration was reloaded (reported on
upstream issues 1680 and 1791). A local TLS server that requires a client
certificate records which certificate each handshake presents.
"""
# pylint: disable=protected-access
import datetime
import os
import socket
import ssl
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from custom_components.xiaomi_home.miot.miot_mips import MipsLocalClient


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _issue(subject: str, key, ca_key, ca_name: x509.Name, serial: int,
           is_ca: bool = False) -> x509.Certificate:
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder()
            .subject_name(_name(subject) if not is_ca else ca_name)
            .issuer_name(ca_name)
            .public_key(key.public_key())
            .serial_number(serial)
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=21))
            .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None),
                           critical=True)
            .sign(ca_key, hashes.SHA256()))


def _pem_cert(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def _pem_key(key) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())


def _write(path: Path, data: bytes) -> None:
    """Replace a file the way MIoTStorage does: write aside, then rename."""
    tmp = path.with_suffix('.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, path)


class _Pki:
    """A CA, a server certificate and client certificates it signs."""

    def __init__(self, tmp_path: Path) -> None:
        self.ca_key = ec.generate_private_key(ec.SECP256R1())
        self.ca_name = _name('MIOT CENTRAL GATEWAY TEST CA')
        ca_cert = _issue('', self.ca_key, self.ca_key, self.ca_name, 1,
                         is_ca=True)
        self.ca_file = tmp_path / 'ca.cert'
        self.ca_file.write_bytes(_pem_cert(ca_cert))
        server_key = ec.generate_private_key(ec.SECP256R1())
        self.server_cert = tmp_path / 'server.cert'
        self.server_key = tmp_path / 'server.key'
        self.server_cert.write_bytes(_pem_cert(_issue(
            'gateway', server_key, self.ca_key, self.ca_name, 2)))
        self.server_key.write_bytes(_pem_key(server_key))
        self.cert_file = tmp_path / 'user.cert'
        self.key_file = tmp_path / 'user.key'
        self.user_key = ec.generate_private_key(ec.SECP256R1())
        _write(self.key_file, _pem_key(self.user_key))

    def issue_user_cert(self, serial: int) -> None:
        _write(self.cert_file, _pem_cert(_issue(
            'user', self.user_key, self.ca_key, self.ca_name, serial)))


class _Gateway:
    """Accepts TLS connections that present a client certificate signed by
    the CA, and records the serial number of each one."""

    def __init__(self, pki: _Pki) -> None:
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(pki.server_cert, pki.server_key)
        self.context.load_verify_locations(pki.ca_file)
        self.context.verify_mode = ssl.CERT_REQUIRED
        self.sock = socket.create_server(('127.0.0.1', 0))
        self.sock.settimeout(5)
        self.port = self.sock.getsockname()[1]
        self.serials: list[int] = []
        self.thread: threading.Thread

    def accept_one(self) -> None:
        def run() -> None:
            conn, _ = self.sock.accept()
            with self.context.wrap_socket(conn, server_side=True) as tls:
                der = tls.getpeercert(binary_form=True)
                self.serials.append(
                    x509.load_der_x509_certificate(der).serial_number)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def wait(self) -> None:
        self.thread.join(timeout=5)
        assert not self.thread.is_alive()


def _local_client(pki: _Pki, port: int) -> MipsLocalClient:
    """A MipsLocalClient whose loop thread sets paho up but does not run."""
    mips = MipsLocalClient.__new__(MipsLocalClient)
    mips._logger = MagicMock()
    mips._home_name = 'test'
    mips._client_id = 'test'
    mips._username = None
    mips._password = None
    mips._host = '127.0.0.1'
    mips._port = port
    mips._ca_file = str(pki.ca_file)
    mips._cert_file = str(pki.cert_file)
    mips._key_file = str(pki.key_file)
    mips._ssl_context = None
    mips._client_cert_stat = None
    mips._mqtt_logger = None
    mips._mqtt = None
    mips._mqtt_fd = -1
    mips._mqtt_timer = None
    mips._mips_reconnect_timer = None
    mips._mips_reconnect_tag = True
    mips._mips_failure_reason = None
    mips._internal_loop = MagicMock()
    mips._MipsClient__mips_start_connect_tries = MagicMock()
    mips._MipsClient__mips_loop_thread()
    return mips


def _connect(mips: MipsLocalClient, gateway: _Gateway) -> None:
    gateway.accept_one()
    mips._MipsClient__mips_connect()
    gateway.wait()


@pytest.fixture(name='pki')
def _pki_fixture(tmp_path: Path) -> _Pki:
    pki = _Pki(tmp_path)
    pki.issue_user_cert(serial=100)
    return pki


def test_reconnect_presents_the_renewed_certificate(pki: _Pki) -> None:
    gateway = _Gateway(pki)
    mips = _local_client(pki, gateway.port)
    assert mips._mqtt._ssl_context is mips._ssl_context

    _connect(mips, gateway)
    pki.issue_user_cert(serial=200)  # MIoTClient.refresh_user_cert_async
    _connect(mips, gateway)

    assert gateway.serials == [100, 200]
    assert any('client certificate changed' in call.args[0]
               for call in mips._logger.info.call_args_list)
    gateway.sock.close()


def test_unchanged_certificate_is_not_loaded_again(pki: _Pki) -> None:
    gateway = _Gateway(pki)
    mips = _local_client(pki, gateway.port)
    loaded = mips._client_cert_stat
    mips._ssl_context = MagicMock(wraps=mips._ssl_context)

    _connect(mips, gateway)

    mips._ssl_context.load_cert_chain.assert_not_called()
    assert mips._client_cert_stat == loaded
    assert gateway.serials == [100]
    gateway.sock.close()


def test_missing_certificate_is_retried(pki: _Pki) -> None:
    """A file error is handled like a failed connect: retried later."""
    mips = _local_client(pki, port=1)
    retry = MagicMock()
    mips._MipsClient__mips_try_reconnect = retry
    mips._mqtt.connect = MagicMock()
    pki.cert_file.unlink()

    mips._MipsClient__mips_connect()

    mips._mqtt.connect.assert_not_called()
    retry.assert_called_once_with()
    assert 'user.cert' in mips._mips_failure_reason
