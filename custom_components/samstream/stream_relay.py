"""Camera streams for the TV app, relayed through Home Assistant.

ffmpeg opens the camera's own stream source directly (one process per
viewer - a TV does not share HA's single go2rtc connection the way its other
consumers do) and remuxes it to fragmented MP4 (video is copied, no
transcoding unless the codec needs it; sound is encoded to AAC), which this
view sends as WebSocket MSE on HA's own port:

    ws://<ha>:8123/api/samstream/tv/{secret}/stream/{name}

Only names HA published for that TV are served, only with that TV's secret,
and only on a connection that comes straight from the TV's own address
(tv_peer.py). `name` is a hash of the source, never the source itself: nothing
below ever sends or logs a raw URL, since `async_get_stream_source` can
return one with credentials embedded.

The corner camera gets pictures (MJPEG) instead, from a one-off address:

    http://<ha>:8123/api/samstream/corner/{token}

`token` is random, kept in memory only (never stored), and lives as long as
the corner box on the TV: it is revoked when the box's time is up, when Home
Assistant closes the box, or when another camera replaces it. Its camera
source is kept in memory too, never in the stream store.

This deliberately does not go through HA's go2rtc integration: go2rtc's own
`hass.data` object is that integration's internal client, not a public API,
and reaching into it would mean using go2rtc's own credentials for requests
it did not make. A source with a strict limit on concurrent viewers (some
NVR channels only allow 2-4) is the trade-off; go2rtc would have shared one
upstream connection across every viewer.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from urllib.parse import ParseResult, urlparse

import aiohttp
from aiohttp import web
from homeassistant.components.camera import async_get_stream_source
from homeassistant.components.camera.helper import get_camera_from_entity_id
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.storage import Store

from .const import CONF_CAMERA_SOUND, CONF_TV_SECRET, DOMAIN
from .tv_peer import async_from_tv

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

    from . import SamstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

# In-memory registry {name: set(entry_id)} of streams a TV may open, rebuilt at
# startup from the persistent store below (lost on restart otherwise, so a
# replayed stream URL would otherwise 404 - "ws closed" on the TV).
_PUBLISHED = f"{DOMAIN}_streams"
# {name: source} alongside _PUBLISHED: the camera's own stream source
# (resolved once via async_get_stream_source, possibly with credentials in
# it). Kept server-side only - never sent to the TV, never logged.
_SOURCES = f"{DOMAIN}_stream_sources"
_STORE = f"{DOMAIN}_stream_store"
_LOADED = f"{DOMAIN}_streams_loaded"
# {name: ffmpeg input options} the camera asks for (HA's `stream_options`), kept
# beside _SOURCES. Raw H.264 (Eufy) has no timestamps of its own and needs
# `use_wallclock_as_timestamps`, the way Home Assistant's own stream opens it.
_OPTIONS = f"{DOMAIN}_stream_options"
# The same options by source, which is what the ffmpeg argument builders know.
_INPUT_OPTIONS: dict[str, list[str]] = {}
# {name: camera entity} and the names already opened once since they were
# published: a camera's source can be a short-lived signed URL (Eufy), so every
# later open asks the camera for a new one.
_CAMERA_OF = f"{DOMAIN}_stream_cameras"
_OPENED = f"{DOMAIN}_stream_opened"
_FRESH_TIMEOUT = 5.0
_STORE_VERSION = 1
_STORE_KEY = f"{DOMAIN}.streams"
_FFMPEG = "ffmpeg"
# The app asks for the stream right after the socket opens.
_REQUEST_TIMEOUT = 10.0
# Codec string for H.265 cameras (the TV's own offer); H.264 is read from avcC.
_HEVC_CODEC = "hvc1.1.6.L153.B0"
_CREDENTIALS_IN_URL = re.compile(r"//[^/@]*@")
# H.264 levels the TV's MSE client is confirmed to accept (tv-app/src/mse.ts
# VIDEO_CODECS). A camera encoding at another level (e.g. Level 5.0,
# "avc1.640032" - some DVRs/NVRs default to it) plays fine through ffmpeg but
# the TV's own decoder refuses it; the stream copy gets transcoded once to a
# safe level instead, rather than asking every camera to be reconfigured.
_TV_SAFE_AVC_CODECS = frozenset({"avc1.640029", "avc1.64002A", "avc1.640033"})
# A TV decoder tops out at 4096x2160 whatever the level label says (a portrait
# 1600x2200 doorbell labelled 5.1 went black), so a bigger copy is re-encoded.
_MAX_COPY_SIZE = (4096, 2160)
_TRANSCODE_LEVEL = "4.1"  # matches avc1.640029 above
# AAC-LC: the one sound codec the TV is sent. Cameras mostly speak G.711.
_AAC_CODEC = "mp4a.40.2"
# A camera can announce a sound track and never send it, or send one ffmpeg
# cannot put next to the picture: if both have not started after this long (real
# cameras take about 1.5 s), the stream is opened without sound.
_AUDIO_START_TIMEOUT = 6.0
# Then it opens without sound straight away for this long, so only one opening
# waits; after that sound is tried again (the camera may have been busy).
_NO_SOUND_SECONDS = 3600.0
# {token: CornerPreview}: the corner pictures a TV may fetch right now.
_PREVIEWS = f"{DOMAIN}_corner_previews"
# A corner address outlives its box by this much: the TV starts the box's own
# timer only once Home Assistant's request reached it.
CORNER_PREVIEW_GRACE = 5.0


# A camera URL can carry its key in the query (Eufy: `access_token=`).
_TOKEN_IN_QUERY = re.compile(
    r"((?:access_)?token|key|password|pwd|auth|signature|sig)=[^&\s\"']+", re.IGNORECASE
)


def _redact(source: str) -> str:
    """Hide credentials before a source can reach a log line or error message."""
    hidden = _CREDENTIALS_IN_URL.sub("//***@", source)
    return _TOKEN_IN_QUERY.sub(r"\1=***", hidden)


def stream_name(source: str) -> str:
    """Return a stable, opaque name for a source (no credentials in it)."""
    return "samstream_" + hashlib.sha256(source.encode()).hexdigest()[:16]


async def _ensure_loaded(hass: HomeAssistant) -> None:
    """Rebuild the in-memory stream registry from the store, once per run.

    Lost on restart otherwise, so a TV replaying a saved stream URL would
    otherwise 404 ("ws closed"). The store keeps {name: {source, entries}}.
    """
    if hass.data.get(_LOADED):
        return
    hass.data[_LOADED] = True
    store: Store[dict[str, Any]] = hass.data.setdefault(
        _STORE, Store(hass, _STORE_VERSION, _STORE_KEY)
    )
    data = await store.async_load()
    published: dict[str, set[str]] = hass.data.setdefault(_PUBLISHED, {})
    sources: dict[str, str] = hass.data.setdefault(_SOURCES, {})
    for name, record in (data or {}).get("streams", {}).items():
        source = record.get("source")
        entries = record.get("entries", [])
        if not isinstance(source, str) or not entries:
            continue
        published.setdefault(name, set()).update(entries)
        sources[name] = source
        options = record.get("options")
        if isinstance(options, list) and all(isinstance(o, str) for o in options):
            _INPUT_OPTIONS[source] = options
        if isinstance(record.get("camera"), str):
            hass.data.setdefault(_CAMERA_OF, {})[name] = record["camera"]


async def _save(hass: HomeAssistant) -> None:
    """Persist the current registry so replays survive a restart."""
    published: dict[str, set[str]] = hass.data.get(_PUBLISHED, {})
    sources: dict[str, str] = hass.data.get(_SOURCES, {})
    streams = {
        name: {
            "source": sources[name],
            "entries": sorted(entries),
            **(
                {"options": _INPUT_OPTIONS[sources[name]]}
                if sources[name] in _INPUT_OPTIONS
                else {}
            ),
            **(
                {"camera": hass.data[_CAMERA_OF][name]}
                if name in hass.data.get(_CAMERA_OF, {})
                else {}
            ),
        }
        for name, entries in published.items()
        if name in sources and entries
    }
    store: Store[dict[str, Any]] = hass.data.setdefault(
        _STORE, Store(hass, _STORE_VERSION, _STORE_KEY)
    )
    await store.async_save({"streams": streams})


def camera_input_options(hass: HomeAssistant, camera: str) -> list[str]:
    """Return the ffmpeg input options the camera entity asks for (HA `stream_options`).

    An integration whose source is a raw H.264 stream (Eufy Mega Security, for
    one) sets `use_wallclock_as_timestamps`; without it ffmpeg has to guess the
    frame times.
    """
    try:
        options = get_camera_from_entity_id(hass, camera).stream_options
    except HomeAssistantError:
        return []
    args: list[str] = []
    if options.get("use_wallclock_as_timestamps"):
        args += ["-use_wallclock_as_timestamps", "1"]
    return args


async def async_publish_stream(
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    source: str,
    input_options: list[str] | None = None,
    camera: str | None = None,
) -> str:
    """Record `source` as servable for this TV; return its (opaque) name.

    Purely local bookkeeping now - no registration call to make, so there is
    nothing here that can be refused or unreachable.
    """
    await _ensure_loaded(hass)
    name = stream_name(source)
    # A camera can be on several TVs at once: each one may open the stream.
    published: dict[str, set[str]] = hass.data.setdefault(_PUBLISHED, {})
    published.setdefault(name, set()).add(entry.entry_id)
    hass.data.setdefault(_SOURCES, {})[name] = source
    hass.data.setdefault(_OPENED, set()).discard(name)
    if camera:
        hass.data.setdefault(_CAMERA_OF, {})[name] = camera
    if input_options:
        _INPUT_OPTIONS[source] = input_options
    else:
        _INPUT_OPTIONS.pop(source, None)
    await _save(hass)
    return name


async def _current_source(hass: HomeAssistant, name: str) -> str | None:
    """Return the source to open now.

    The first open after publishing uses the published one. Every later open
    asks the camera for a new source, because a camera can hand out a short-lived
    signed URL that a reconnect (the corner picture reconnects on its own) would
    find expired. Falls back to the stored one.
    """
    source: str | None = hass.data.get(_SOURCES, {}).get(name)
    opened: set[str] = hass.data.setdefault(_OPENED, set())
    camera = hass.data.get(_CAMERA_OF, {}).get(name)
    if source is None or name not in opened or not camera:
        opened.add(name)
        return source
    try:
        async with asyncio.timeout(_FRESH_TIMEOUT):
            fresh = await async_get_stream_source(hass, camera)
    except HomeAssistantError, TimeoutError:
        return source
    if not fresh or fresh == source:
        return source
    options = camera_input_options(hass, camera)
    hass.data[_SOURCES][name] = fresh
    if options:
        _INPUT_OPTIONS[fresh] = options
    _LOGGER.debug("%s gave a new stream source for a reconnect", camera)
    return fresh


def _local_base(hass: HomeAssistant) -> ParseResult:
    """Home Assistant's internal URL: the TV is on the local network."""
    try:
        base = get_url(hass, allow_external=False, allow_cloud=False)
    except NoURLAvailableError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="no_internal_url"
        ) from err
    return urlparse(base)


def tv_stream_url(hass: HomeAssistant, entry: SamstreamConfigEntry, name: str) -> str:
    """WebSocket URL the TV app opens for a published stream."""
    parsed = _local_base(hass)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    secret = entry.data[CONF_TV_SECRET]
    return f"{scheme}://{parsed.netloc}/api/samstream/tv/{secret}/stream/{name}"


@dataclass(slots=True)
class CornerPreview:
    """One corner camera box on one TV: what it shows, and who reads it now."""

    entry_id: str
    source: str
    camera: str | None
    input_options: list[str]
    size: str
    fit: str
    expires: float = 0.0  # loop time
    cancel_expiry: CALLBACK_TYPE | None = None
    # The request streaming it now: a reconnect from the TV replaces it.
    reader: asyncio.Task[Any] | None = None
    # Opened once already: a reconnect asks the camera for a new source.
    opened: bool = False
    readers: int = field(default=0)  # connections so far, for the debug log


def publish_corner_preview(  # noqa: PLR0913 - what the box shows
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    *,
    source: str,
    camera: str | None,
    input_options: list[str],
    size: str,
    fit: str,
    seconds: float,
) -> tuple[str, str]:
    """Make a one-off picture address for a corner box; return (token, URL).

    Valid for `seconds` (plus a short grace) unless armed again or revoked.
    Nothing here is stored: a restart forgets it.
    """
    parsed = _local_base(hass)
    token = secrets.token_urlsafe(32)
    hass.data.setdefault(_PREVIEWS, {})[token] = CornerPreview(
        entry_id=entry.entry_id,
        source=source,
        camera=camera,
        input_options=list(input_options),
        size=size,
        fit=fit,
    )
    arm_corner_preview(hass, token, seconds)
    return token, f"{parsed.scheme}://{parsed.netloc}/api/samstream/corner/{token}"


@callback
def arm_corner_preview(hass: HomeAssistant, token: str, seconds: float) -> None:
    """(Re)start the time a corner address stays valid: `seconds` from now."""
    preview: CornerPreview | None = hass.data.get(_PREVIEWS, {}).get(token)
    if preview is None:
        return
    if preview.cancel_expiry is not None:
        preview.cancel_expiry()
    delay = seconds + CORNER_PREVIEW_GRACE
    preview.expires = hass.loop.time() + delay
    preview.cancel_expiry = async_call_later(
        hass, delay, partial(_expire_corner_preview, hass, token)
    )


@callback
def _expire_corner_preview(hass: HomeAssistant, token: str, _now: datetime) -> None:
    preview: CornerPreview | None = hass.data.get(_PREVIEWS, {}).get(token)
    if preview is not None:
        preview.cancel_expiry = None  # it just ran
    revoke_corner_preview(hass, token)


@callback
def revoke_corner_preview(hass: HomeAssistant, token: str | None) -> None:
    """Forget a corner address and stop its picture stream (ffmpeg included)."""
    if token is None:
        return
    preview: CornerPreview | None = hass.data.get(_PREVIEWS, {}).pop(token, None)
    if preview is None:
        return
    if preview.cancel_expiry is not None:
        preview.cancel_expiry()
        preview.cancel_expiry = None
    if preview.reader is not None:
        # Its `finally` kills ffmpeg; the TV's next try gets a 404.
        preview.reader.cancel()


class SamstreamStreamView(HomeAssistantView):
    """Serve a published stream to the TV as go2rtc-style WebSocket MSE."""

    url = "/api/samstream/tv/{secret}/stream/{name}"
    name = "api:samstream:tv_stream"
    # The TV app has no HA token; its per-TV secret (from the package) is the key.
    requires_auth = False

    async def get(
        self, request: web.Request, secret: str, name: str
    ) -> web.StreamResponse:
        """Upgrade to WebSocket and stream fMP4 until either side stops."""
        hass = request.app[KEY_HASS]
        await _ensure_loaded(hass)
        entry = _published_for(hass, name, secret)
        if entry is None or not await async_from_tv(hass, request, entry):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        source = await _current_source(hass, name)
        if not source:
            return web.Response(status=HTTPStatus.NOT_FOUND)

        socket = web.WebSocketResponse(heartbeat=30)
        await socket.prepare(request)
        try:
            offered = await _wait_for_request(socket)
            if offered is not None:
                # An app that cannot play AAC (or predates sound) gets video only.
                audio = _AAC_CODEC in offered and _sound_wanted(hass, secret)
                await _serve(socket, source, audio=audio)
        finally:
            await socket.close()
            _drop_heartbeat(socket)
        return socket


def _drop_heartbeat(socket: web.WebSocketResponse) -> None:
    """Stop aiohttp re-arming the heartbeat once the socket is closed.

    aiohttp 3.14 resets the heartbeat for data that arrives after close() (the
    TV's own close frame), so a 30 s ping timer would outlive the connection.
    Its reset path does nothing when no heartbeat interval is set.
    """
    if hasattr(socket, "_heartbeat"):
        socket._heartbeat = None  # noqa: SLF001
    cancel = getattr(socket, "_cancel_heartbeat", None)
    if callable(cancel):
        cancel()


def _published_for(hass: HomeAssistant, name: str, secret: str) -> ConfigEntry | None:
    """Return the TV owning `secret`, if the stream `name` was published for it."""
    for entry_id in hass.data.get(_PUBLISHED, {}).get(name, ()):
        entry = hass.config_entries.async_get_entry(entry_id)
        known = entry.data.get(CONF_TV_SECRET) if entry else None
        if entry and known and secrets.compare_digest(str(known), secret):
            return entry
    return None


def _allowed(hass: HomeAssistant, name: str, secret: str) -> bool:
    """Tell whether `secret` is a TV the stream `name` was published for."""
    return _published_for(hass, name, secret) is not None


def _sound_wanted(hass: HomeAssistant, secret: str) -> bool:
    """Tell whether the TV owning `secret` has camera sound switched on."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        known = entry.data.get(CONF_TV_SECRET)
        if known and secrets.compare_digest(str(known), secret):
            return bool(entry.options.get(CONF_CAMERA_SOUND, True))
    return False


async def _wait_for_request(socket: web.WebSocketResponse) -> str | None:
    """Wait for the app's `{"type": "mse", "value": <codecs>}` request.

    Returns the codecs it offers ("" when it names none), None for no request.
    """
    with contextlib.suppress(TimeoutError, ValueError, AttributeError):
        message = await socket.receive(timeout=_REQUEST_TIMEOUT)
        if message.type is aiohttp.WSMsgType.TEXT:
            request = json.loads(message.data)
            if request.get("type") == "mse":
                return str(request.get("value", ""))
    return None


async def _preview_source(hass: HomeAssistant, preview: CornerPreview) -> str:
    """Return the source to open now (see `_current_source`, for a corner box).

    The first connection uses the source the box was made with. A reconnect
    asks the camera for a new one, since it can hand out short-lived signed
    URLs. Kept in memory only.
    """
    if not preview.opened or not preview.camera:
        preview.opened = True
        return preview.source
    try:
        async with asyncio.timeout(_FRESH_TIMEOUT):
            fresh = await async_get_stream_source(hass, preview.camera)
    except HomeAssistantError, TimeoutError:
        return preview.source
    if fresh and fresh != preview.source:
        preview.source = fresh
        preview.input_options = camera_input_options(hass, preview.camera)
        _LOGGER.debug("%s gave a new stream source for a reconnect", preview.camera)
    return preview.source


class SamstreamMjpegView(HomeAssistantView):
    """Serve a corner box's camera as MJPEG, to the TV showing the box.

    The corner camera is drawn over another app, which holds the TV's video
    decoder, so it is sent as pictures. This transcodes (unlike the MSE view),
    so it only runs while a TV shows a camera in a corner.

    One connection per box: the TV reconnects about a second after any drop,
    and that new connection replaces the old one (whose ffmpeg is stopped),
    because Home Assistant may not have seen the old one end yet.
    """

    url = "/api/samstream/corner/{token}"
    name = "api:samstream:tv_mjpeg"
    requires_auth = False

    async def get(self, request: web.Request, token: str) -> web.StreamResponse:
        """Stream JPEG frames until the TV stops reading or the box goes."""
        hass = request.app[KEY_HASS]
        previews: dict[str, CornerPreview] = hass.data.get(_PREVIEWS, {})
        preview = previews.get(token)
        entry = (
            hass.config_entries.async_get_entry(preview.entry_id) if preview else None
        )
        if (
            preview is None
            or entry is None
            or not await async_from_tv(hass, request, entry)
            # The box can have gone while the address was checked.
            or previews.get(token) is not preview
            or hass.loop.time() >= preview.expires
        ):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        if note := request.query.get("note", ""):
            # Why the TV dropped its last picture connection (only it can see).
            _LOGGER.debug("TV app corner picture, last connection: %s", note[:300])
        task = asyncio.current_task()
        if preview.reader is not None and preview.reader is not task:
            preview.reader.cancel()  # the TV's earlier connection, replaced
        preview.reader = task
        preview.readers += 1
        try:
            return await _send_pictures(hass, request, preview)
        finally:
            if preview.reader is task:
                preview.reader = None


async def _send_pictures(
    hass: HomeAssistant, request: web.Request, preview: CornerPreview
) -> web.StreamResponse:
    """Run ffmpeg for one corner connection and send what it makes."""
    source = await _preview_source(hass, preview)
    process = await _start_ffmpeg(
        mjpeg_args(
            source,
            PICTURE_SIZES.get(preview.size, PICTURE_SIZES["medium"]),
            preview.fit,
            input_options=preview.input_options,
        )
    )
    response = web.StreamResponse(
        headers={
            "Content-Type": f"multipart/x-mixed-replace;boundary={MJPEG_BOUNDARY}",
            "Cache-Control": "no-store",
        }
    )
    started = time.monotonic()
    first: float | None = None  # seconds to the first picture
    frames = sent = 0
    ended_by = "the TV closed the connection"
    try:
        await response.prepare(request)
        stdout = process.stdout
        while stdout is not None and (chunk := await stdout.read(65536)):
            if first is None:
                first = time.monotonic() - started
            frames += chunk.count(b"Content-length:")
            sent += len(chunk)
            await response.write(chunk)
        ended_by = "ffmpeg stopped (the source ended or ffmpeg failed)"
    except ConnectionError, aiohttp.ClientError:
        pass  # The TV went away.
    except asyncio.CancelledError:
        ended_by = "the box closed, or the TV connected again"
        raise
    finally:
        # Before the kill below: None means ffmpeg was still running.
        exit_code = getattr(process, "returncode", None)
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        await asyncio.sleep(0)  # let the error reader see the last bytes
        _LOGGER.debug(
            "TV picture stream %d from %s ended after %.1f s: %s, ffmpeg exit %s, "
            "%d pictures (%d KB), first after %s s (source: %s; ffmpeg said: %s)",
            preview.readers,
            _redact(source),
            time.monotonic() - started,
            ended_by,
            exit_code,
            frames,
            sent // 1024,
            "no picture" if first is None else f"{first:.1f}",
            _redact(_ffmpeg_input(process)),
            _redact(_ffmpeg_said(process)) or "nothing",
        )
    return response


MJPEG_BOUNDARY = "ffmpeg"  # ffmpeg's mpjpeg muxer default


# Corner camera picture sizes, as drawn on the TV (see CornerCamera.cs).
PICTURE_SIZES = {"small": (480, 270), "medium": (640, 360), "large": (880, 496)}


def _rtsp_args(source: str) -> list[str]:
    """Ask for RTSP over TCP, only for RTSP sources.

    ffmpeg refuses any other input (an HTTP or MPEG-TS stream, as Eufy gives)
    with "Option rtsp_transport not found".
    """
    if source.lower().startswith(("rtsp://", "rtsps://")):
        return ["-rtsp_transport", "tcp"]
    return []


def _input_args(source: str) -> list[str]:
    """Everything that goes before `-i`: RTSP transport and the camera's own options."""
    return [*_rtsp_args(source), *_INPUT_OPTIONS.get(source, [])]


def mjpeg_args(
    source: str,
    size: tuple[int, int],
    fit: str = "contain",
    *,
    input_options: list[str] | None = None,
) -> list[str]:
    """Decode the restream to 8 JPEG frames a second at `size` (multipart).

    `fit` is how it fills the box, as in the TV app: `contain` letterboxes (never
    stretched), `cover` fills the box and crops the overflow, `fill` stretches.
    `input_options` are the camera's own ffmpeg options; without them, those
    recorded for `source` when it was published are used.
    """
    width, height = size
    if fit == "fill":
        shape = f"scale={width}:{height}"
    elif fit == "cover":
        shape = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}"
        )
    else:
        shape = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
        )
    picture = f"fps=8,{shape}"
    return [
        _FFMPEG,
        "-hide_banner",
        "-loglevel",
        "level+info",
        "-nostats",
        "-probesize",
        "500000",
        "-analyzeduration",
        "1000000",
        *(
            _input_args(source)
            if input_options is None
            else [*_rtsp_args(source), *input_options]
        ),
        "-i",
        source,
        "-an",
        "-vf",
        picture,
        "-q:v",
        "6",
        "-f",
        "mpjpeg",
        "pipe:1",
    ]


# No "-fflags nobuffer" in any of these: it makes ffmpeg drop what it read while
# probing, key frame included, so the first picture waited for the next one (up
# to 4 s more on a camera with long key frame intervals).


# With sound, both tracks start from zero: some cameras (EZVIZ) stamp picture and
# sound with unrelated clocks, which puts them hours apart or crashes the muxer.
_COPY_FROM_ZERO = ["-bsf:v", "setts=pts=PTS-STARTPTS:dts=DTS-STARTPTS"]
# The re-encode must stay inside what a level 4.1 decoder accepts: a 2K doorbell
# (2560x1920) labelled 4.1 plays as a black picture on the TV. Fit the video in
# 1920x1080 (never enlarged, even sides) and make it plain 4:2:0 limited range.
_ENCODE_FIT = (
    "scale=w='min(1920,iw)':h='min(1080,ih)'"
    ":force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p"
)


def _sound_args(*, audio: bool) -> list[str]:
    """Add the first sound track, if the source has one, as AAC."""
    if not audio:
        return []
    return [
        "-map",
        "0:a:0?",  # "?": a camera without sound is not an error
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-b:a",
        "96k",
        "-af",
        "asetpts=PTS-STARTPTS",
    ]


def ffmpeg_args(source: str, *, audio: bool = False) -> list[str]:
    """Remux to fragmented MP4 on stdout, in small fragments (video copied)."""
    return [
        _FFMPEG,
        "-hide_banner",
        "-loglevel",
        "level+info",
        "-nostats",
        "-probesize",
        "500000",
        "-analyzeduration",
        "1000000",
        *_input_args(source),
        "-i",
        source,
        "-map",
        "0:v:0",
        "-c",
        "copy",
        *(_COPY_FROM_ZERO if audio else []),
        *_sound_args(audio=audio),
        "-f",
        "mp4",
        "-movflags",
        "empty_moov+default_base_moof+frag_keyframe",
        "-frag_duration",
        "100000",
        "pipe:1",
    ]


def transcode_args(source: str, *, audio: bool = False) -> list[str]:
    """Re-encode the video track to a level the TV's MSE client accepts.

    Used only once a copy's codec turns out not to be in `_TV_SAFE_AVC_CODECS`
    (most cameras never hit this; it's the fallback, not the default).
    """
    return [
        _FFMPEG,
        "-hide_banner",
        "-loglevel",
        "level+info",
        "-nostats",
        "-probesize",
        "500000",
        "-analyzeduration",
        "1000000",
        *_input_args(source),
        "-i",
        source,
        "-map",
        "0:v:0",
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-level:v",
        _TRANSCODE_LEVEL,
        "-preset",
        "ultrafast",  # first picture in ~2.4 s instead of ~5.5 s (veryfast)
        "-tune",
        "zerolatency",
        "-vf",
        f"{'setpts=PTS-STARTPTS,' if audio else ''}{_ENCODE_FIT}",
        *_sound_args(audio=audio),
        "-f",
        "mp4",
        "-movflags",
        "empty_moov+default_base_moof+frag_keyframe",
        "-frag_duration",
        "100000",
        "pipe:1",
    ]


_STDERR_TAIL = 2000
_STDERR_HEAD = 3000
_SIZE_FIELD = 4  # the length that starts every MP4 box
_TKHD_MIN = 84  # the smallest track header box, which ends with width and height


async def _keep_tail(
    stream: asyncio.StreamReader | None, tail: bytearray, head: bytearray
) -> None:
    """Read ffmpeg's output to the end, keeping the first and the last bytes."""
    if stream is None:
        return
    while chunk := await stream.read(4096):
        if len(head) < _STDERR_HEAD:
            head += chunk[: _STDERR_HEAD - len(head)]
        tail += chunk
        del tail[:-_STDERR_TAIL]


async def _start_ffmpeg(args: list[str]) -> asyncio.subprocess.Process:
    """Start ffmpeg; its error output is kept for `_ffmpeg_said`."""
    process = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    tail, head = bytearray(), bytearray()
    process.samstream_tail = tail  # type: ignore[attr-defined]
    process.samstream_head = head  # type: ignore[attr-defined]
    process.samstream_reader = asyncio.ensure_future(  # type: ignore[attr-defined]
        _keep_tail(getattr(process, "stderr", None), tail, head)
    )
    return process


def _ffmpeg_said(process: asyncio.subprocess.Process) -> str:
    """Return the last lines ffmpeg printed on its error output, for the debug log."""
    tail = getattr(process, "samstream_tail", b"")
    lines = bytes(tail).decode("utf-8", "replace").splitlines()
    # Informational lines describe the input (see `_ffmpeg_input`); the rest is trouble.
    problems = [line for line in lines if line.strip() and "[info]" not in line]
    return "\n".join(problems).strip()[-500:]


def _ffmpeg_input(process: asyncio.subprocess.Process) -> str:
    """Describe what ffmpeg found in the source (format, size, rate), for the log."""
    head = getattr(process, "samstream_head", b"")
    found = []
    for line in bytes(head).decode("utf-8", "replace").splitlines():
        if "Stream #0" in line and "Video:" in line:
            found.append(line.split("Stream #", 1)[1].split("[info]")[-1].strip())
        elif "Input #0," in line:
            found.append(line.split("Input #0,", 1)[1].split(" from ")[0].strip(" ,"))
    return "; ".join(found) or "nothing reported"


def video_size(init: bytes) -> tuple[int, int] | None:
    """Return the video track's width and height from an fMP4 init segment (`tkhd`)."""
    at = init.find(b"tkhd")
    if at < _SIZE_FIELD:
        return None
    size = int.from_bytes(init[at - _SIZE_FIELD : at], "big")
    box = init[at - _SIZE_FIELD : at - _SIZE_FIELD + size]
    if len(box) < _TKHD_MIN:
        return None
    width = int.from_bytes(box[-8:-4], "big") >> 16
    height = int.from_bytes(box[-4:], "big") >> 16
    return (width, height) if width and height else None


async def _kill(process: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(ProcessLookupError):
        process.kill()
    await process.wait()


# Sources already found not TV-safe: go straight to the transcode next time
# instead of opening the stream twice (saves ~1.3 s of the door-camera start).
_NEEDS_TRANSCODE: set[str] = set()
# Sources whose sound did not start: when to try it again (loop time).
_NO_SOUND: dict[str, float] = {}


async def _open_stream(
    source: str, *, audio: bool
) -> tuple[asyncio.subprocess.Process, bytes, str]:
    """Start ffmpeg and read up to the init segment; the process dies on failure."""
    args = transcode_args if source in _NEEDS_TRANSCODE else ffmpeg_args
    process = await _start_ffmpeg(args(source, audio=audio))
    started = False
    try:
        if process.stdout is None:  # pragma: no cover - PIPE always gives a reader
            msg = "ffmpeg has no output"
            raise ValueError(msg)
        init, codec = await _read_init(process.stdout)
        await asyncio.sleep(0)  # let the error reader see ffmpeg's description
        _LOGGER.debug(
            "TV stream from %s opened. Source: %s. Sending: %s %s%s",
            _redact(source),
            _redact(_ffmpeg_input(process)),
            codec,
            "x".join(map(str, video_size(init) or ("?", "?"))),
            ", re-encoded" if source in _NEEDS_TRANSCODE else ", copied",
        )
        started = True
    finally:
        if not started:
            await _kill(process)
    return process, init, codec


def _copy_is_safe(codec: str, init: bytes) -> bool:
    """Tell whether the TV can decode the camera's own video as it is."""
    if codec != _HEVC_CODEC and codec not in _TV_SAFE_AVC_CODECS:
        return False
    size = video_size(init)
    return size is None or (
        size[0] <= _MAX_COPY_SIZE[0] and size[1] <= _MAX_COPY_SIZE[1]
    )


async def _open_playable(
    source: str, *, audio: bool
) -> tuple[asyncio.subprocess.Process, bytes, str]:
    """Open a stream the TV can decode, transcoding the video if it must be."""
    transcoding = source in _NEEDS_TRANSCODE
    process, init, codec = await _open_stream(source, audio=audio)
    if not transcoding and not _copy_is_safe(codec, init):
        _LOGGER.debug(
            "TV stream from %s: %s %s not TV-safe, transcoding instead of copying",
            _redact(source),
            codec,
            "x".join(map(str, video_size(init) or ("?", "?"))),
        )
        await _kill(process)
        _NEEDS_TRANSCODE.add(source)
        process, init, codec = await _open_stream(source, audio=audio)
    return process, init, codec


def _fragment_tracks(moof: bytes) -> set[int]:
    """Track ids that have samples in a `moof` box (from its `tfhd` boxes)."""
    tracks: set[int] = set()
    at = moof.find(b"tfhd")
    while at >= 0:
        tracks.add(int.from_bytes(moof[at + 8 : at + 12], "big"))
        at = moof.find(b"tfhd", at + 4)
    return tracks


async def _read_until_both(reader: asyncio.StreamReader) -> bytes:
    """Read whole fragments until picture (track 1) and sound (2) have both come."""
    head, seen = b"", set()
    while True:
        kind, box = await _read_box(reader)
        head += box
        if kind == b"moof":
            seen |= _fragment_tracks(box)
        elif kind == b"mdat" and seen >= {1, 2}:
            return head


async def _open_with_sound(
    source: str,
) -> tuple[asyncio.subprocess.Process, bytes, str]:
    """Open with sound, and see both tracks arrive before the TV is told so.

    The returned init segment includes the first fragments already read.
    """
    async with asyncio.timeout(_AUDIO_START_TIMEOUT):  # one limit for it all
        process, init, codec = await _open_playable(source, audio=True)
        if b"mp4a" not in init or process.stdout is None:
            return process, init, codec  # This camera has no sound track.
        started = False
        try:
            init += await _read_until_both(process.stdout)
            started = True
        finally:
            if not started:
                await _kill(process)
    return process, init, codec


async def _serve(
    socket: web.WebSocketResponse, source: str, *, audio: bool = False
) -> None:
    try:
        opened, failed = None, False
        now = asyncio.get_running_loop().time()
        if audio and now >= _NO_SOUND.get(source, 0.0):
            try:
                opened = await _open_with_sound(source)
            except (ValueError, EOFError, ConnectionError, TimeoutError) as err:
                failed = True
                _LOGGER.debug(
                    "TV stream from %s did not start with sound (%s), trying without",
                    _redact(source),
                    type(err).__name__,
                )
        process, init, codec = opened or await _open_playable(source, audio=False)
        if failed:  # The picture alone works: the sound was the problem.
            _NO_SOUND[source] = now + _NO_SOUND_SECONDS
    except (ValueError, EOFError, ConnectionError) as err:
        await socket.send_str(json.dumps({"type": "error", "value": str(err)}))
        return
    stdout = process.stdout
    if stdout is None:  # pragma: no cover - checked by _open_stream
        return
    if b"mp4a" in init:
        codec = f"{codec},{_AAC_CODEC}"
    await socket.send_str(
        json.dumps({"type": "mse", "value": f'video/mp4; codecs="{codec}"'})
    )
    await socket.send_bytes(init)
    sent = [0, 0]  # fragments and bytes the TV has been sent
    tasks = [
        asyncio.ensure_future(_send_fmp4(stdout, socket, sent)),
        asyncio.ensure_future(_until_closed(socket)),
    ]
    started = time.monotonic()
    done: set[asyncio.Task[None]] = set()
    try:
        done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        exit_code = getattr(process, "returncode", None)  # None: still running
        await _kill(process)
        await asyncio.sleep(0)  # let the error reader see the last bytes
        # Which side went first tells a camera that stopped from a TV that left.
        who = (
            "the source stopped sending"
            if tasks[0] in done
            else "the TV closed the connection"
            if tasks[1] in done
            else "cancelled"
        )
        _LOGGER.debug(
            "TV stream from %s ended after %.1f s: %s, ffmpeg exit %s, "
            "%d fragments (%d KB) sent (ffmpeg said: %s)",
            _redact(source),
            time.monotonic() - started,
            who,
            exit_code,
            sent[0],
            sent[1] // 1024,
            _redact(_ffmpeg_said(process)) or "nothing",
        )
        for task in tasks:
            with contextlib.suppress(
                asyncio.CancelledError, asyncio.IncompleteReadError, ConnectionError
            ):
                await task


async def _until_closed(socket: web.WebSocketResponse) -> None:
    async for _message in socket:
        pass


async def _read_box(reader: asyncio.StreamReader) -> tuple[bytes, bytes]:
    """Read one top-level MP4 box; return (type, whole box)."""
    header = await reader.readexactly(8)
    size = int.from_bytes(header[:4], "big")
    if size == 1:
        header += await reader.readexactly(8)
        size = int.from_bytes(header[8:16], "big")
    if size < len(header):
        msg = f"bad MP4 box size {size}"
        raise ValueError(msg)
    return header[4:8], header + await reader.readexactly(size - len(header))


def mse_codec(init: bytes) -> str:
    """RFC 6381 codec string for the video track in an fMP4 init segment."""
    avcc = init.find(b"avcC")
    if avcc >= 0:
        return "avc1." + init[avcc + 5 : avcc + 8].hex().upper()
    if b"hvcC" in init:
        return _HEVC_CODEC
    msg = "no H.264/H.265 video track"
    raise ValueError(msg)


async def _read_init(reader: asyncio.StreamReader) -> tuple[bytes, str]:
    """Read ffmpeg's init segment (up to and including `moov`).

    Returns it with its codec string. Raises `ValueError` if it has no
    H.264/H.265 track.
    """
    init = b""
    while True:
        kind, box = await _read_box(reader)
        init += box
        if kind == b"moov":
            break
    return init, mse_codec(init)


async def _send_fmp4(
    reader: asyncio.StreamReader,
    socket: web.WebSocketResponse,
    sent: list[int] | None = None,
) -> None:
    """Send whole fragments as they arrive (the init segment already went).

    `sent` (fragments, bytes) is kept up to date for the debug log.
    """
    fragment = b""
    while True:
        kind, box = await _read_box(reader)
        fragment += box
        # A moof is useless without its mdat; send them together.
        if kind != b"moof":
            await socket.send_bytes(fragment)
            if sent is not None:
                sent[0] += 1
                sent[1] += len(fragment)
            fragment = b""
