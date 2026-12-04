"""Onboard a Samsung TV for local control, all in Python.

One blocking driver, `onboard_tv`, does what the `oicseek/` spike split across
`otm_onboard.py`, `acl_cloud.py` and `setcloud_sid.py` with a compiled C helper:

1. discover the TV's dynamic secure port and read its device UUID (plain CoAP);
2. take ownership over a DTLS-PSK PIN session (derives the owner PSK);
3. over the owner session, grant ourselves access and clear the idle-revert;
4. install the local cloud's CA and a cloud-UUID ACL entry, then point the TV's
   cloud address at us so it dials the HA cloud server.

`trigger_pin` makes the TV show its PIN; `release_tv` hands it back to
SmartThings (`pstat cm=1`). CoAP quirks handled (separate CON responses, Block2
token reuse, application/cbor) follow docs/ocf-local-protocol.md sections 4-5
and 14.7. Run these in an executor; they block.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import os
import socket
import time
import uuid
from dataclasses import asdict, dataclass

from aiosamstream.exceptions import OcfOnboardError, OcfTvOwnedError

from . import cbor
from .coap_tcp import (
    URI_PATH,
    URI_QUERY,
    CoapError,
    code_text,
    encode_body,
    is_success,
    parse_body,
)
from .dtls import DtlsPskClient

_LOGGER = logging.getLogger(__name__)

GET, POST = 0x01, 0x02
_CON, _ACK = 0, 2
_EMPTY = 0x00
_CONTENT_FORMAT = 12
_BLOCK2 = 23
_APP_CBOR = 60  # the TV speaks application/cbor; it 4.06s application/vnd.ocf+cbor
_OXM_CBOR = 10000  # content-format for the plain-CoAP PIN trigger
_U8_MAX = 0xFF  # a value above this needs two bytes
_CBOR_UINT16 = 0x19  # CBOR head byte for a following uint16

_PLAIN_PORT = 5683
_MCAST = "224.0.1.187"
_PBKDF2_ITERS = 1000
# How long to let the TV's DTLS stack settle between the PIN session closing
# and the owner session opening (see onboard_tv).
_OWNER_SESSION_SETTLE = 2.0
_PIN_IDENTITY = b"oic.sec.doxm.rdp"

DOXM = "/oic/sec/doxm"
PSTAT = "/oic/sec/pstat"
CRED = "/oic/sec/cred"
ACL = "/oic/sec/acl"
RES = "/oic/res"
PROVISIONING = "/sec/provisioninginfo"
CLOUD_CONF = "/CoapCloudConfResURI"
EASY_SETUP = "/EasySetupResURI"

# The /sec/tv/* resources the cloud ACE must grant the cloud UUID (section 14.7).
_CLOUD_TARGETS = (
    "/sec/tv/contentinfo",
    "/sec/tv/inputsource",
    "/sec/tv/audio",
    "/sec/tv/switch/binary",
    "/sec/tv/channel",
    "/sec/tv/mode/picture",
    "/sec/tv/mode/sound",
    "/sec/tv/inputsourcelist",
    "/sec/tv/deviceinfo",
    "/sec/tv/mediaInput",
    "/sec/tv/thingstatus",
    "/sec/tv/contentinfo/thumbnail",
)
_PROV = "x.com.samsung.provisioning."
_PERM_CRUDN = 31


@dataclass(frozen=True, slots=True)
class OnboardResult:
    """What onboarding learned, enough to control and later release the TV."""

    device_uuid: str  # the TV's doxm deviceuuid (PBKDF2 salt, owner-PSK input)
    obt_uuid: str  # our controller (owner) UUID
    owner_psk_hex: str  # the derived operational PSK
    secure_port: int


@dataclass(frozen=True, slots=True)
class OnboardBundle:
    """The cloud details a LAN onboarding tool needs to point a TV at HA.

    Home Assistant shows this (base64, via `encode_bundle`); the LAN tool decodes
    it so the user never copies the CA, token and address by hand.
    """

    address: str  # the host the TV dials (HA's LAN address)
    cis: str  # coaps+tcp://host:port written to the TV
    cloud_uuid: str  # the cloud identity (server cert CN + ACL subject)
    obt_uuid: str  # HA's controller UUID, so HA can later release the TV
    token: str  # the access token the TV presents at sign-up
    ca_pem: str  # HA's cloud CA, installed on the TV as a trust anchor


def encode_bundle(bundle: OnboardBundle) -> str:
    """Pack a bundle into one copy-pasteable base64 string."""
    return base64.urlsafe_b64encode(json.dumps(asdict(bundle)).encode()).decode()


def decode_bundle(blob: str) -> OnboardBundle:
    """Read a bundle produced by `encode_bundle` (raises on malformed input)."""
    data = json.loads(base64.urlsafe_b64decode(blob.strip().encode()))
    return OnboardBundle(**{k: data[k] for k in OnboardBundle.__dataclass_fields__})


def encode_credential(result: OnboardResult) -> str:
    """Pack the owner credential so the LAN tool can hand it back to HA."""
    return base64.urlsafe_b64encode(json.dumps(asdict(result)).encode()).decode()


def decode_credential(blob: str) -> OnboardResult:
    """Read a credential produced by `encode_credential` (raises on malformed)."""
    data = json.loads(base64.urlsafe_b64decode(blob.strip().encode()))
    return OnboardResult(**{k: data[k] for k in OnboardResult.__dataclass_fields__})


# --------------------------------------------------------------------------- #
# CoAP over UDP (plain) and over DTLS                                          #
# --------------------------------------------------------------------------- #
def _uuid16(value: str) -> bytes:
    return uuid.UUID(value).bytes


def _build_coap(  # noqa: PLR0913, PLR0917
    code: int,
    token: bytes,
    message_id: bytes,
    msg_type: int,
    href: str,
    payload: bytes | None,
    query: str | None,
    block2: tuple[int, int] | None = None,
    cfmt: int = _APP_CBOR,
) -> bytes:
    options: list[tuple[int, bytes]] = [
        (URI_PATH, seg.encode()) for seg in href.strip("/").split("/") if seg
    ]
    if payload is not None:
        value = cfmt.to_bytes(2 if cfmt > _U8_MAX else 1, "big")
        options.append((_CONTENT_FORMAT, value))
    if query:
        options += [(URI_QUERY, item.encode()) for item in query.split("&") if item]
    if block2 is not None:
        num, szx = block2
        block = num << 4 | szx
        options.append((_BLOCK2, block.to_bytes(2 if block > _U8_MAX else 1, "big")))
    head = bytes([1 << 6 | (msg_type & 3) << 4 | len(token) & 0xF, code]) + message_id
    return head + token + encode_body(tuple(options), payload or b"")


@dataclass(frozen=True, slots=True)
class _Reply:
    msg_type: int
    code: int
    message_id: bytes
    token: bytes
    options: tuple[tuple[int, bytes], ...]
    payload: bytes


def _parse_coap(data: bytes) -> _Reply:
    tkl = data[0] & 0xF
    msg_type = (data[0] >> 4) & 3
    options, payload = parse_body(data[4 + tkl :])
    return _Reply(msg_type, data[1], data[2:4], data[4 : 4 + tkl], options, payload)


class _SecureCoap:
    """CoAP requests over an open DTLS session, with Block2 and separate responses."""

    def __init__(self, session: DtlsPskClient, timeout: float = 6.0) -> None:
        self._session = session
        self._timeout = timeout

    def _collect(self, packet: bytes, token: bytes) -> _Reply | None:
        self._session.send(packet)
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            try:
                datagram = self._session.recv(timeout=1.5)
            except TimeoutError:
                self._session.send(packet)  # CoAP CON retransmit (stable id/token)
                continue
            reply = _parse_coap(datagram)
            if reply.code == _EMPTY or reply.token != token:
                continue  # empty ACK or someone else's message
            if reply.msg_type == _CON:  # separate response — acknowledge it
                self._session.send(bytes([0x60, 0x00]) + reply.message_id)
            return reply
        return None

    def request(
        self,
        code: int,
        href: str,
        payload: bytes | None = None,
        query: str | None = None,
    ) -> tuple[str | None, object]:
        token = os.urandom(4)  # the TV ties Block2 follow-ups to the first token
        full = b""
        num, szx = 0, 6
        last_code: int | None = None
        while True:
            packet = _build_coap(
                code,
                token,
                os.urandom(2),
                _CON,
                href,
                payload,
                query,
                block2=(num, szx) if num else None,
            )
            reply = self._collect(packet, token)
            if reply is None:
                if full:
                    msg = f"timeout after {len(full)} bytes of {href}"
                    raise OcfOnboardError(msg)
                return None, None
            last_code = reply.code
            full += reply.payload
            block2 = [value for number, value in reply.options if number == _BLOCK2]
            if not block2:
                break
            value = int.from_bytes(block2[0], "big")
            if not (value >> 3) & 1:  # "more" bit clear: last block
                break
            szx, num = value & 7, (value >> 4) + 1
        data = cbor.loads(full) if full else None
        return (code_text(last_code) if last_code is not None else None), data

    def get(self, href: str, query: str | None = None) -> object:
        _, data = self.request(GET, href, query=query)
        return data

    def post(self, href: str, body: object, query: str | None = None) -> str | None:
        code, _ = self.request(POST, href, payload=cbor.dumps(body), query=query)
        return code


# Some TVs (a 2018 NU8002 in issue #16) stop answering unicast on 5683 but still
# answer a multicast `/oic/res` from a random high port, and that port takes
# plain unicast too (docs/ocf-local-protocol.md section 2). Remember it per TV.
_REPLY_PORTS: dict[str, int] = {}


def _plain_request(
    ip: str, href: str, code: int, payload: bytes | None = None, timeout: float = 4.0
) -> _Reply | None:
    # The plain-CoAP PIN trigger uses content-format 10000 (section 5), not 60.
    packet = _build_coap(
        code, b"", os.urandom(2), _CON, href, payload, None, cfmt=_OXM_CBOR
    )
    ports = [_PLAIN_PORT]
    if (alt := _REPLY_PORTS.get(ip)) is not None:
        ports.append(alt)
    datagram = None
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout / len(ports))
        try:
            sock.sendto(packet, (ip, port))
            datagram, _ = sock.recvfrom(8192)
            break
        except (TimeoutError, OSError):
            continue
        finally:
            sock.close()
    if datagram is None:
        return None
    try:
        return _parse_coap(datagram)
    except CoapError:
        # A stray or retransmitted datagram (we do not match the token) can be
        # mis-framed; treat it like no reply so the caller retries rather than
        # crashing the flow.
        _LOGGER.debug("Ignoring an unparseable plain-CoAP datagram from %s", ip)
        return None


# --------------------------------------------------------------------------- #
# discovery and the PIN trigger (plain CoAP)                                   #
# --------------------------------------------------------------------------- #
def _scan_secure_port(buffer: bytes) -> int | None:
    pos = 0
    while (found := buffer.find(b"\x64port", pos)) >= 0:  # CBOR text(4) "port"
        start = found + 5
        if start < len(buffer) and buffer[start] == _CBOR_UINT16:  # uint16 follows
            return int.from_bytes(buffer[start + 1 : start + 3], "big")
        pos = found + 1
    return None


def _local_ip(ip: str) -> str:
    """Return the host address that routes to `ip` (the multicast interface)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((ip, 9))
        return str(sock.getsockname()[0])
    finally:
        sock.close()


def discover(ip: str) -> tuple[int, str]:
    """Return (secure port, device UUID), reading both over plain CoAP.

    Raises `OcfOnboardError` if the TV does not answer — it must be awake and
    reachable over UDP (from a bridge-networked Docker host it is not; see
    docs/ocf-local-protocol.md section 10). Unicast to the TV's 5683 is flaky,
    so retry it, then fall back to multicast.
    """
    port = None
    for _ in range(3):
        res = _plain_request(ip, RES, GET)
        port = _scan_secure_port(res.payload) if res else None
        if port is not None:
            break
    if port is None:
        port = _discover_multicast(ip)
    if port is None:
        msg = f"could not find {ip}'s secure port; is the TV on and reachable?"
        raise OcfOnboardError(msg)
    doxm = _plain_request(ip, DOXM, GET)
    if doxm is None:
        # Silent on 5683: the multicast reply's source port may still answer.
        _discover_multicast(ip)
        doxm = _plain_request(ip, DOXM, GET)
    body = cbor.loads(doxm.payload) if doxm and doxm.payload else None
    device_uuid = body.get("deviceuuid") if isinstance(body, dict) else None
    if not isinstance(device_uuid, str):
        msg = f"could not read {ip}'s device UUID"
        raise OcfOnboardError(msg)
    return port, device_uuid


def _discover_multicast(ip: str) -> int | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    # Send out the interface that routes to the TV (needed with multiple NICs).
    with contextlib.suppress(OSError):
        sock.setsockopt(
            socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(_local_ip(ip))
        )
    sock.settimeout(3)
    packet = _build_coap(GET, os.urandom(4), os.urandom(2), 1, RES, None, None)
    try:
        for _ in range(4):
            sock.sendto(packet, (_MCAST, _PLAIN_PORT))
            try:
                datagram, source = sock.recvfrom(16384)
            except TimeoutError:
                continue
            if source[0] == ip and (port := _scan_secure_port(datagram)) is not None:
                if source[1] != _PLAIN_PORT:
                    _REPLY_PORTS[ip] = source[1]
                return port
    finally:
        sock.close()
    return None


def trigger_pin(ip: str) -> None:
    """Ask the TV to show its Random-PIN (plain CoAP `oxmsel=1`).

    Retries the request: a single dropped UDP datagram should not look like an
    unreachable TV (which would wrongly send setup to the LAN helper). Raises
    `OcfTvOwnedError` when the TV already has an owner (e.g. still added in
    SmartThings): an owned TV refuses the request and shows no PIN.
    """
    payload = cbor.dumps({"oxmsel": 1})
    for _ in range(3):
        reply = _plain_request(ip, DOXM, POST, payload=payload)
        if reply is not None and is_success(reply.code):
            return
    # No success after retries (a dropped or stray datagram, or a refusal): find
    # out why — an owned TV answers the GET with owned=true.
    doxm = _plain_request(ip, DOXM, GET)
    body = cbor.loads(doxm.payload) if doxm and doxm.payload else None
    if isinstance(body, dict) and body.get("owned") is True:
        msg = "the TV already has an owner (SmartThings); remove it there first"
        raise OcfTvOwnedError(msg)
    msg = "the TV did not accept the PIN request; wake it and try again"
    raise OcfOnboardError(msg)


# --------------------------------------------------------------------------- #
# the onboarding driver                                                        #
# --------------------------------------------------------------------------- #
def _open(  # noqa: PLR0913
    ip: str,
    port: int,
    identity: bytes,
    psk: bytes,
    *,
    obt: bytes = b"",
    server: bytes = b"",
) -> tuple[DtlsPskClient, _SecureCoap, bytes]:
    session = DtlsPskClient(
        ip,
        port,
        identity,
        psk,
        obt_uuid=obt or b"\x00" * 16,
        server_uuid=server or b"\x00" * 16,
    )
    session.connect()
    owner_psk = session.handshake()
    return session, _SecureCoap(session), owner_psk


def onboard_tv(  # noqa: PLR0913
    ip: str,
    pin: str,
    *,
    obt_uuid: str,
    ca_der: bytes,
    cloud_uuid: str,
    cis: str,
    access_token: str,
    device_uuid: str | None = None,
    secure_port: int | None = None,
) -> OnboardResult:
    """Own the TV with `pin`, then point it at the local cloud `cis`.

    `ca_der` is the cloud CA (DER), `cloud_uuid` its UUID (the server cert CN),
    `access_token` the token the TV presents at sign-up. Returns the credential
    needed to control and later release the TV.
    """
    # The secure port and the device UUID can change while the user reads and
    # types the PIN (issue #16), so look again now. What the caller found
    # earlier is only the fallback when the TV does not answer this time.
    try:
        secure_port, device_uuid = discover(ip)
    except OcfOnboardError:
        if secure_port is None or device_uuid is None:
            raise
        _LOGGER.debug("onboard: re-discovery failed; using the earlier port")

    owner_psk = _take_ownership(ip, secure_port, pin, device_uuid, obt_uuid)
    # The TV's embedded DTLS stack needs a moment after closing the PIN
    # session before it can handshake a new one: opening the owner session
    # immediately gets "no server Finished" (confirmed live: 0/1 without this
    # pause, 1/1 with it, both phases otherwise identical). Not a timeout on
    # our end - the TV's own session teardown is still in flight.
    time.sleep(_OWNER_SESSION_SETTLE)
    _provision_cloud(
        ip,
        secure_port,
        device_uuid,
        obt_uuid,
        owner_psk,
        ca_der,
        cloud_uuid,
        cis,
        access_token,
    )
    return OnboardResult(device_uuid, obt_uuid, owner_psk.hex(), secure_port)


def _take_ownership(
    ip: str, port: int, pin: str, device_uuid: str, obt_uuid: str
) -> bytes:
    """Run the PIN-session ownership writes; return the derived owner PSK."""
    pin_psk = hashlib.pbkdf2_hmac(
        "sha256", pin.encode("ascii"), _uuid16(device_uuid), _PBKDF2_ITERS, dklen=16
    )
    session, coap, owner_psk = _open(
        ip,
        port,
        _PIN_IDENTITY,
        pin_psk,
        obt=_uuid16(obt_uuid),
        server=_uuid16(device_uuid),
    )
    try:
        steps = [
            (PSTAT, {"om": 4}),
            (DOXM, {"devowneruuid": obt_uuid}),
            (DOXM, {"rowneruuid": obt_uuid}),
            (PSTAT, {"rowneruuid": obt_uuid}),
            # empty privatedata: the TV derives its own copy of the owner PSK
            (
                CRED,
                {
                    "creds": [
                        {
                            "credtype": 1,
                            "subjectuuid": obt_uuid,
                            "privatedata": {
                                "encoding": "oic.sec.encoding.raw",
                                "data": b"",
                            },
                        }
                    ],
                    "rowneruuid": obt_uuid,
                },
            ),
            (DOXM, {"owned": True}),
        ]
        for href, body in steps:
            code = coap.post(href, body)
            _LOGGER.debug("onboard PIN %s -> %s", href, code)
            if code is None:
                msg = f"ownership step {href} got no response"
                raise OcfOnboardError(msg)
    finally:
        session.close()
    return owner_psk


def _provision_cloud(  # noqa: PLR0913, PLR0917
    ip: str,
    port: int,
    device_uuid: str,
    obt_uuid: str,
    owner_psk: bytes,
    ca_der: bytes,
    cloud_uuid: str,
    cis: str,
    access_token: str,
) -> None:
    """Over the owner session: finalize access, install CA/ACE, point `cis` at us."""
    session, coap, _ = _open(ip, port, _uuid16(obt_uuid), owner_psk)
    try:
        coap.post(
            ACL,
            {
                "aclist": {
                    "aces": [
                        {
                            "subjectuuid": obt_uuid,
                            "resources": [{"href": "*"}],
                            "permission": _PERM_CRUDN,
                        }
                    ]
                },
                "rowneruuid": obt_uuid,
            },
        )
        # Clear TAKE_OWNER so ownership holds. Write tm (the client-settable
        # target mode) then cm as two separate POSTs, in that order: this TV's
        # pstat handler can 4.00 a combined {tm,cm} write and leave finalization
        # incomplete. This matches the proven oicseek/otm_full.py sequence.
        coap.post(PSTAT, {"tm": 0})
        coap.post(PSTAT, {"cm": 0})

        coap.post(
            CRED,
            {
                "creds": [
                    {
                        "credtype": 8,
                        "subjectuuid": device_uuid,
                        "credusage": "trust_ca",
                        "optionaldata": {
                            "encoding": "oic.sec.encoding.der",
                            "data": ca_der,
                            "revstat": False,
                        },
                    }
                ],
                "rowneruuid": obt_uuid,
            },
        )
        _add_cloud_ace(coap, obt_uuid, cloud_uuid)
        _point_cloud(coap, cis, access_token)
    finally:
        session.close()


def _add_cloud_ace(coap: _SecureCoap, obt_uuid: str, cloud_uuid: str) -> None:
    """Add (read-modify-write) an ACE granting the cloud UUID the /sec/tv/* reads."""
    acl = coap.get(ACL)
    existing = acl.get("aclist", {}).get("aces", []) if isinstance(acl, dict) else []
    aces = [ace for ace in existing if ace.get("subjectuuid") != cloud_uuid]
    aces.append(
        {
            "subjectuuid": cloud_uuid,
            "resources": [{"href": href} for href in _CLOUD_TARGETS] + [{"href": "*"}],
            "permission": _PERM_CRUDN,
        }
    )
    coap.post(
        ACL,
        {"aclist": {"aces": aces}, "rowneruuid": obt_uuid},
        query="if=oic.if.baseline",
    )


def _point_cloud(coap: _SecureCoap, cis: str, access_token: str) -> None:
    """Write `cis` after opening a provisioning session (section 14.7 kick)."""
    conf = {
        "apn": "samstream",
        "cis": cis,
        "at": access_token,
        "x.com.samsung.clientid": "samstream",
        "x.com.samsung.uid": "samstream",
        "x.com.samsung.refreshtoken": access_token,
        "x.com.samsung.iatt": 1,
    }
    for attempt in range(3):
        session_id = f"samstream{int(time.time() * 10) % 1000000:06d}"
        begin = {_PROV + "sessionid": session_id}
        agree = {_PROV + "tncagreed": True, _PROV + "sessionid": session_id}
        coap.post(PROVISIONING, begin, query="if=oic.if.a")
        coap.post(PROVISIONING, agree, query="if=oic.if.a")
        coap.post(CLOUD_CONF, conf)
        time.sleep(1)
        current = coap.get(CLOUD_CONF)
        if isinstance(current, dict) and current.get("cis") == cis:
            _LOGGER.debug("onboard: cis stored on attempt %d", attempt + 1)
            return
    msg = "the TV did not store the cloud address (cis); retry after re-provisioning"
    raise OcfOnboardError(msg)


def _is_unowned(ip: str) -> bool:
    """Whether the TV's plain-CoAP `doxm` reports `owned: false` right now.

    Used to tell "the TV already has no owner" (an earlier release, a TV-side
    reset) from a real failure to reach it, which must not be swallowed.
    """
    doxm = _plain_request(ip, DOXM, GET)
    body = cbor.loads(doxm.payload) if doxm and doxm.payload else None
    return isinstance(body, dict) and body.get("owned") is False


def release_tv(
    ip: str,
    obt_uuid: str,
    owner_psk_hex: str,
    secure_port: int | None = None,
) -> None:
    """Hand the TV back to SmartThings: as owner, `POST /oic/sec/pstat {cm:1}`.

    No Smart-Hub reset; apps and settings are kept (section 7). An owner
    session that cannot be opened is only treated as "already unowned" after
    confirming that with `doxm` over plain CoAP — raising `OcfOnboardError`
    otherwise, so a real failure (TV asleep, network drop, stale credential)
    is never mistaken for a successful release. A silent false "released"
    here would leave the TV still owned by this Home Assistant with no way
    back in short of a TV-side factory/network reset.
    """
    try:
        session, coap = _open_owner(ip, obt_uuid, owner_psk_hex, secure_port)
    except Exception as err:  # re-raised below unless confirmed unowned
        if _is_unowned(ip):
            _LOGGER.debug("release: %s is already unowned: %s", ip, err)
            return
        msg = (
            f"could not release {ip}: {err}; it may still be owned by this "
            "Home Assistant"
        )
        raise OcfOnboardError(msg) from err
    try:
        code = coap.post(PSTAT, {"cm": 1})
    finally:
        session.close()
    # A reply code alone proved nothing in issue #16: the TV stayed owned. Ask
    # it, and only call this released once it says so.
    for _ in range(3):
        time.sleep(1)
        if _is_unowned(ip):
            return
    msg = (
        f"{ip} still reports an owner after the release request "
        f"(reply {code}); it may still be owned by this Home Assistant"
    )
    raise OcfOnboardError(msg)


def _open_owner(
    ip: str, obt_uuid: str, owner_psk_hex: str, secure_port: int | None
) -> tuple[DtlsPskClient, _SecureCoap]:
    """Open the owner session; the stored port may be stale, so look again once."""
    psk = bytes.fromhex(owner_psk_hex)
    ports = [secure_port] if secure_port is not None else []
    last: Exception | None = None
    for attempt in range(2):
        if attempt or not ports:
            try:
                fresh, _ = discover(ip)
            except OcfOnboardError as err:
                last = err
                continue
            if fresh not in ports:
                ports.append(fresh)
        for port in ports[-1:] if attempt else ports:
            try:
                session, coap, _ = _open(ip, port, _uuid16(obt_uuid), psk)
            except Exception as err:  # noqa: BLE001
                last = err
            else:
                return session, coap
    msg = str(last) if last else "no secure port"
    raise OcfOnboardError(msg)
