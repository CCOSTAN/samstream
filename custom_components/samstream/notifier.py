"""Talk to the native .NET notifier app running on the TV (`:8181`).

The notifier posts a real Samsung notification (title + text, with a chime) over
whatever is playing, which the web-app notice cannot do, and draws the corner
camera there. It also says whether video is playing or paused. HA reaches it with
plain HTTP on the TV's LAN address (GET for a notification and the playback
state, POST for the camera). Only HA may use it: every request is signed
with HMAC-SHA256 over its fields, using the TV's per-TV secret, and carries a
timestamp and a single-use nonce so a captured request cannot be replayed. The
notifier refuses anything missing, stale, replayed or wrongly signed.

The key the notifier checks is the same `tv_secret` HA stamps into the package at
install (`res/shared.key`), the credential the web app already uses.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import logging
import secrets
import time
import zipfile
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from yarl import URL

from .const import NOTIFICATION_ICONS
from .validation import vol

_LOGGER = logging.getLogger(__name__)

# The notifier app (the .NET companion that posts native notifications) and the
# port its listener binds (see tv-app/notifier-dotnet). It is its own nodisplay
# package; the web app starts it. Tizen has no Web-UI + .NET hybrid.
NOTIFIER_APP_ID = "org.samstream.notifier"
NOTIFIER_PORT = 8181
# The key file HA stamps into the .tpk; the notifier reads it from its res dir.
NOTIFIER_KEY_FILE = "res/shared.key"
# The notifier refuses a request whose timestamp is off by more than this; keep
# HA's own deadline under it so a slow request fails as "stale", not a false post.
_SKEW_SECONDS = 30
_TIMEOUT = aiohttp.ClientTimeout(total=5)
_HEALTH_TIMEOUT = aiohttp.ClientTimeout(total=3)
# Asked on every poll, so a silent TV must not hold the poll up.
_PLAYBACK_TIMEOUT = aiohttp.ClientTimeout(total=2)
PLAYBACK_STATES = ("playing", "paused", "none")
# The corner camera request's fields, in the order the notifier signs them.
CAMERA_FIELDS = (
    "corner",
    "size",
    "seconds",
    "url",
    "title",
    "message",
    "text_position",
    "text_size",
)
# The still picture request's fields, in the order the notifier signs them.
IMAGE_FIELDS = (
    "corner",
    "size",
    "seconds",
    "url",
    "title",
    "message",
    "fit",
    "icon",
    "chime",
)
# The caption has room for two lines; longer text would only bloat the URL.
_MAX_TEXT = 300
# A picture's address travels inside the signed request, so it is kept short.
_MAX_IMAGE_URL = 2048


def notification_icon(value: Any) -> str:
    """Validate `show_notification`'s `icon`: a bundled picture's name, or empty."""
    if value in ("", None):
        return ""
    if value in NOTIFICATION_ICONS:
        return str(value)
    msg = f"icon must be one of: {', '.join(NOTIFICATION_ICONS)}"
    raise vol.Invalid(msg)


def notification_image(value: Any) -> str:
    """Validate `show_notification`'s `image`: an http or https address, or empty.

    The TV downloads it, so only those two schemes make sense; `file:`,
    `javascript:` and the like are refused here, before anything is signed.
    Addresses on the home network are the normal case (a camera snapshot), so
    private ranges are deliberately allowed.
    """
    if value in ("", None):
        return ""
    text = str(value).strip()
    problem = None
    host = None
    scheme = ""
    if len(text) > _MAX_IMAGE_URL:
        problem = f"image address is longer than {_MAX_IMAGE_URL} characters"
    elif any(char.isspace() or not char.isprintable() for char in text):
        problem = "image address must not contain spaces or control characters"
    else:
        try:
            parts = urlsplit(text)
            scheme, host = parts.scheme, parts.hostname
        except ValueError:
            problem = "image is not a valid address"
    if problem is None and (scheme not in ("http", "https") or not host):
        problem = "image must be an http:// or https:// address"
    if problem is not None:
        raise vol.Invalid(problem)
    return text


def _signature(secret: str, parts: list[str]) -> str:
    """Return the hex HMAC-SHA256 the notifier recomputes to authorize a request.

    `parts` are joined with newlines, in the order the notifier rebuilds them:
    ts, nonce, then the request's own fields.
    """
    message = "\n".join(parts).encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def signed_notify_url(  # noqa: PLR0913 - one argument per notification field
    host: str,
    secret: str,
    title: str,
    content: str,
    *,
    icon: str = "",
    image: str = "",
    now: float | None = None,
) -> URL:
    """Build the signed GET URL HA sends the notifier for one notification.

    `icon` selects a bundled icon by name (res/icons/<icon>.png on the TV);
    `image` is an http(s) URL the notifier downloads and shows (e.g. a camera
    snapshot). Both are covered by the signature, so they can't be tampered with.
    """
    return _signed_url(
        host,
        secret,
        "/notify",
        [title, content, icon, image],
        {"title": title, "content": content, "icon": icon, "image": image},
        now=now,
    )


def _signed_url(  # noqa: PLR0913 - the parts of one signed request
    host: str,
    secret: str,
    path: str,
    fields: list[str],
    query: dict[str, str],
    *,
    now: float | None = None,
) -> URL:
    ts = str(int(now if now is not None else time.time()))
    nonce = secrets.token_hex(8)
    sig = _signature(secret, [ts, nonce, *fields])
    return URL.build(
        scheme="http",
        host=host,
        port=NOTIFIER_PORT,
        path=path,
        query={**query, "ts": ts, "nonce": nonce, "sig": sig},
    )


def signed_camera_url(
    host: str, secret: str, view: dict[str, str], *, now: float | None = None
) -> URL:
    """Build the signed POST URL that shows the corner camera (`CAMERA_FIELDS`)."""
    query = {key: view[key] for key in CAMERA_FIELDS}
    query["title"] = query["title"][:_MAX_TEXT]
    query["message"] = query["message"][:_MAX_TEXT]
    return _signed_url(
        host, secret, "/camera", ["camera", *query.values()], query, now=now
    )


def signed_image_url(
    host: str, secret: str, view: dict[str, str], *, now: float | None = None
) -> URL:
    """Build the signed POST URL that shows a still picture (`IMAGE_FIELDS`).

    It lives under `/camera/` so a notifier without it answers 404 before
    anything else, and the caller falls back to the plain notification.
    """
    query = {key: view[key] for key in IMAGE_FIELDS}
    query["title"] = query["title"][:_MAX_TEXT]
    query["message"] = query["message"][:_MAX_TEXT]
    return _signed_url(
        host,
        secret,
        "/camera/image",
        ["camera/image", *query.values()],
        query,
        now=now,
    )


async def _async_camera_post(hass: HomeAssistant, host: str, url: URL) -> bool:
    session = async_get_clientsession(hass)
    try:
        async with session.post(url, timeout=_TIMEOUT) as resp:
            if resp.status == HTTPStatus.OK:
                return True
            _LOGGER.debug(
                "Notifier on %s refused %s: HTTP %s", host, url.path, resp.status
            )
            return False
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.debug("Could not reach the notifier on %s: %s", host, err)
        return False


async def async_show_camera(
    hass: HomeAssistant, host: str, secret: str, view: dict[str, str]
) -> bool:
    """Show a camera in a corner of the TV; True when the notifier accepted it."""
    return await _async_camera_post(hass, host, signed_camera_url(host, secret, view))


async def async_show_image(
    hass: HomeAssistant, host: str, secret: str, view: dict[str, str]
) -> bool:
    """Show a still picture in a box on the TV; True when the notifier took it.

    True means the request was accepted, not that the picture was fetched: if the
    TV cannot fetch it, the notifier posts the ordinary notification itself.
    """
    return await _async_camera_post(hass, host, signed_image_url(host, secret, view))


async def async_camera_message(
    hass: HomeAssistant, host: str, secret: str, message: str
) -> bool:
    """Change the text on the corner camera, if one is showing."""
    message = message[:_MAX_TEXT]
    url = _signed_url(
        host,
        secret,
        "/camera/message",
        ["camera/message", message],
        {"message": message},
    )
    return await _async_camera_post(hass, host, url)


async def async_close_camera(hass: HomeAssistant, host: str, secret: str) -> bool:
    """Remove the corner camera from the TV."""
    url = _signed_url(host, secret, "/camera/close", ["camera/close"], {})
    return await _async_camera_post(hass, host, url)


async def async_notifier_alive(hass: HomeAssistant, host: str) -> bool:
    """Return True if the notifier answers its unauthenticated health check."""
    session = async_get_clientsession(hass)
    url = URL.build(scheme="http", host=host, port=NOTIFIER_PORT, path="/health")
    try:
        async with session.get(url, timeout=_HEALTH_TIMEOUT) as resp:
            return resp.status == HTTPStatus.OK
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.debug("Notifier health check failed on %s: %s", host, err)
        return False


@dataclass(frozen=True)
class Playback:
    """What the TV's video decoder shows."""

    # The decoder interrupt line this TV has ("sdp_dv", "sdp_ovde").
    line: str
    # "playing", "paused" or "none"; None while the notifier is still measuring.
    state: str | None
    # Interrupts per second, for calibrating another model.
    rate: int


async def async_playback(
    hass: HomeAssistant, host: str, secret: str
) -> Playback | None:
    """Ask whether video is playing; None when the TV cannot tell.

    None covers a notifier that is not running or predates this, and a TV with
    no known decoder line.
    """
    session = async_get_clientsession(hass)
    url = _signed_url(host, secret, "/playback", ["playback"], {})
    try:
        async with session.get(url, timeout=_PLAYBACK_TIMEOUT) as resp:
            if resp.status != HTTPStatus.OK:
                return None
            answer = await resp.json(content_type=None)
        line, state, rate = answer["line"], answer["state"], int(answer["rate"])
    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as err:
        _LOGGER.debug("No playback state from %s: %s", host, err)
        return None
    if not isinstance(line, str) or not line:
        return None
    return Playback(line, state if state in PLAYBACK_STATES else None, rate)


async def async_post_native(  # noqa: PLR0913 - one argument per notification field
    hass: HomeAssistant,
    host: str,
    secret: str,
    title: str,
    content: str,
    *,
    icon: str = "",
    image: str = "",
) -> bool:
    """Post a native notification to the TV; True on a 200, False otherwise.

    Never raises: an unreachable or refusing notifier is a soft miss so the
    caller can fall back to the web-app notice.
    """
    session = async_get_clientsession(hass)
    url = signed_notify_url(host, secret, title, content, icon=icon, image=image)
    try:
        async with session.get(url, timeout=_TIMEOUT) as resp:
            if resp.status == HTTPStatus.OK:
                return True
            _LOGGER.debug("Notifier on %s refused the post: HTTP %s", host, resp.status)
            return False
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.debug("Could not reach the notifier on %s: %s", host, err)
        return False


def stamp_notifier_key(tpk: bytes, secret: str) -> bytes:
    """Return the notifier package with the TV's shared key written into it.

    Mirrors how the web app's `samstream.json` is added — a pure zip rewrite, so
    no .NET toolchain is needed in HA. The notifier reads `res/shared.key` and
    refuses every post when it is absent, so stamping is what lets HA in.
    """
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(tpk)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for item in source.infolist():
            if item.filename != NOTIFIER_KEY_FILE:
                target.writestr(item, source.read(item))
        target.writestr(NOTIFIER_KEY_FILE, secret)
    return out.getvalue()
