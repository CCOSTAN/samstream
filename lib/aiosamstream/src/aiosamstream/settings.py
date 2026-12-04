"""The TV's Quick Settings, read over the `com.samsung.tv.mobilebff` channel.

The SmartThings phone app reads the TV's Quick Settings row (picture mode,
sound mode, Energy Saving Solution, sleep timer, ...) over a WebSocket channel
on the TLS port, beside the remote-control and art channels. Verified on a
QN800C (Tizen 9, Arabic menus) and a 2024 Frame:

  1. open  wss://<host>:8002/api/v2/channels/com.samsung.tv.mobilebff?name=..&token=..
  2. wait for `ms.channel.connect` (it may carry a new token), then `ms.channel.ready`;
  3. emit the event `/sec/tv/appdata/mobilebff` whose `data` is a JSON string
     `{"version": "0.2", "id": "get.settings.data", "seqId": .., "params": {}, ..}`;
  4. the reply comes on the same event with our `seqId`, `statusCode` "100" and
     `response`: a list of tiles;
  5. sometimes the TV then walks its tiles again and sends each as
     `event.setting.update`, about one every 0.6-1.3 s (the QN800C did on the
     first read of the day, taking 10 s; later reads got none). These are merged
     in, the last one winning, until none came for QUIET seconds (at most
     COLLECT_LIMIT in all). A reply can hold a placeholder (the QN800C's picture
     mode as one dimmed item, while the real list has five); those are kept but
     flagged `placeholder`, and never replace a real value.

Only reads are sent. Tile titles and labels are in the TV's menu language, so
the value of a setting is taken from parts that are not translated: the item id
after `@` (`picturemode@Eco`, `sleeptimer@TimerOff`), else an `_on`/`_off` icon
name (Energy Saving Solution and AI Mode carry nothing else).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import aiohttp

from .const import WS_PORT_SECURE
from .exceptions import (
    SamstreamAuthError,
    SamstreamConnectionError,
    SamstreamError,
    SamstreamTimeoutError,
)

SETTINGS_ENDPOINT = "com.samsung.tv.mobilebff"
SETTINGS_EVENT = "/sec/tv/appdata/mobilebff"
ENERGY_SAVING = "energysavingsolution"

_PREFIX = "s/setting.layer."
_SOURCES = "get.extsources"
_LAUNCH_SOURCE = "launch.extsource"
_SOURCE_PREFIX = "s/source.layer."
_READ = "get.settings.data"
_UPDATE = "event.setting.update"
_OK = "100"
# Tiles never passed on: the Wi-Fi network name, paired Bluetooth devices, and
# links that only open a screen on the TV.
PRIVATE_TILES = frozenset({"network", "bt_devices", "more", "support", "multiview"})
_ON_OFF_ICON = re.compile(r"_(on|off)(?:\.[a-z]+)?$", re.IGNORECASE)

_LOGGER = logging.getLogger(__name__)

READY_TIMEOUT = 10.0
# After `ms.channel.connect`, how long to wait for `ms.channel.ready` before asking.
_READY_GRACE = 3.0
REPLY_TIMEOUT = 10.0
# Keep merging `event.setting.update` until none came for QUIET seconds (the
# largest gap seen was 1.3 s), but stop after COLLECT_LIMIT in any case.
QUIET = 2.5
COLLECT_LIMIT = 15.0


@dataclass(frozen=True, slots=True)
class TvSetting:
    """One Quick Settings tile as the TV reports it now."""

    key: str  # the tile id without its prefix, e.g. "energysavingsolution"
    value: str | None  # untranslated token ("on", "Eco", "TimerOff"); None if none
    label: str | None  # what the TV shows, in its menu language ("35/50", "Off")
    choices: tuple[str, ...]  # the tokens of every option, in the TV's order
    dimmed: bool  # greyed out on the TV (e.g. picture settings in Art Mode)
    # One greyed-out option only: the TV may be showing a stand-in, not the
    # real value (the QN800C answered "Standard" while the mode was Eco).
    placeholder: bool = False

    @property
    def is_on(self) -> bool | None:
        """For an on/off tile: whether it is on; None for any other value."""
        if self.value in ("on", "On"):
            return True
        if self.value in ("off", "Off"):
            return False
        return None


def _token(element: dict[str, Any]) -> str | None:
    """Return the untranslated value of one option of a tile."""
    item_id = element.get("id")
    if isinstance(item_id, str) and "@" in item_id:
        token = item_id.rsplit("@", 1)[1]
        if token:
            return token
    icon = element.get("icon")
    if isinstance(icon, str) and (found := _ON_OFF_ICON.search(icon)):
        return found.group(1).lower()
    return None


def _text(element: dict[str, Any], key: str) -> str | None:
    value = element.get(key)
    return value if isinstance(value, str) and value else None


def _options(tile: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Return a tile's options when every one is well formed, else None."""
    elements = tile.get("elements")
    if not isinstance(elements, list) or not elements:
        return None
    if not all(isinstance(item, dict) for item in elements):
        return None
    return elements


def _index(tile: dict[str, Any], count: int) -> int | None:
    """Return the position of the current option, None when out of range."""
    try:
        index = int(tile.get("current_element_index", 0))
    except TypeError, ValueError:
        return None
    return index if 0 <= index < count else None


def parse_tile(tile: object) -> TvSetting | None:
    """Read one tile (`{"id", "current_element_index", "elements", ...}`)."""
    if not isinstance(tile, dict):
        return None
    tile_id = tile.get("id")
    if not isinstance(tile_id, str) or not tile_id.startswith(_PREFIX):
        return None
    key = tile_id.removeprefix(_PREFIX)
    options = _options(tile)
    if not key or key in PRIVATE_TILES or options is None:
        return None
    index = _index(tile, len(options))
    if index is None:
        return None
    current = options[index]
    return TvSetting(
        key=key,
        value=_token(current),
        label=_text(current, "subTitle"),
        choices=tuple(t for item in options if (t := _token(item)) is not None),
        dimmed=current.get("dim") == "true",
        placeholder=len(options) == 1 and current.get("dim") == "true",
    )


def parse_tiles(tiles: object) -> dict[str, TvSetting]:
    """Read a list of tiles; malformed and private ones are left out."""
    out: dict[str, TvSetting] = {}
    for tile in tiles if isinstance(tiles, list) else ():
        if (setting := parse_tile(tile)) is not None:
            out[setting.key] = setting
    return out


@dataclass(frozen=True, slots=True)
class TvSource:
    """One input the TV lists (Live TV, HDMI 1) under the name it shows."""

    source_id: str  # e.g. "s/source.layer.hdmi@HDMI1", what `launch_source` takes
    name: str  # what the TV shows: "PC", "HDMI1", "TV"
    current: bool  # on screen now
    powered: bool  # something on the input is switched on


def parse_sources(response: object) -> tuple[TvSource, ...]:
    """Read the `get.extsources` reply; malformed entries are left out."""
    out: list[TvSource] = []
    for item in response if isinstance(response, list) else ():
        if not isinstance(item, dict):
            continue
        source_id, title = item.get("sourceId"), item.get("title")
        if (
            isinstance(source_id, str)
            and source_id.startswith(_SOURCE_PREFIX)
            and isinstance(title, str)
            and title
        ):
            out.append(
                TvSource(
                    source_id=source_id,
                    name=title,
                    current=item.get("currentSource") == "true",
                    powered=item.get("powerState") == "1",
                )
            )
    return tuple(out)


def _merge(into: dict[str, TvSetting], new: dict[str, TvSetting]) -> None:
    """Add `new` to `into`, the last wins; a placeholder never hides a real value."""
    for key, setting in new.items():
        old = into.get(key)
        if setting.placeholder and old is not None and not old.placeholder:
            continue
        into[key] = setting


class SettingsChannel:
    """One read of the Quick Settings: open, ask, collect, close."""

    def __init__(
        self,
        host: str,
        session: aiohttp.ClientSession,
        *,
        token: str | None,
        name: str,
        on_token: Callable[[str], None] | None = None,
    ) -> None:
        """Create a reader for `host`; nothing connects until `read()`."""
        self._host = host
        self._session = session
        self._token = token
        self._name = name
        self._on_token = on_token

    @property
    def _url(self) -> str:
        name = base64.b64encode(self._name.encode()).decode("ascii")
        url = (
            f"wss://{self._host}:{WS_PORT_SECURE}"
            f"/api/v2/channels/{SETTINGS_ENDPOINT}?name={name}"
        )
        if self._token:
            url += f"&token={self._token}"
        return url

    async def read(self) -> dict[str, TvSetting]:
        """Return the TV's Quick Settings by key (see the module docstring)."""
        try:
            # A TV in standby may not accept on this port: fail fast, never wake it.
            async with asyncio.timeout(READY_TIMEOUT):
                ws = await self._session.ws_connect(
                    self._url, ssl=False, heartbeat=None
                )
        except (aiohttp.ClientError, OSError, TimeoutError) as err:
            msg = f"Cannot open the settings channel on {self._host}:{WS_PORT_SECURE}"
            raise SamstreamConnectionError(msg) from err
        try:
            await self._wait_ready(ws)
            seq_id = f"samstream.{uuid.uuid4().hex[:12]}"
            await ws.send_json(
                {
                    "method": "ms.channel.emit",
                    "params": {
                        "event": SETTINGS_EVENT,
                        "to": "host",
                        "data": json.dumps(
                            {
                                "version": "0.2",
                                "id": _READ,
                                "seqId": seq_id,
                                "lastUpdated": "",
                                "params": {},
                                "timeout": int(REPLY_TIMEOUT * 1000),
                            }
                        ),
                    },
                }
            )
            settings = await self._wait_reply(ws, seq_id)
            _merge(settings, await self._collect_updates(ws))
            return settings
        finally:
            with contextlib.suppress(aiohttp.ClientError, OSError):
                await ws.close()

    async def command(
        self, command_id: str, params: dict[str, Any] | None = None
    ) -> object:
        """Send one command on the channel and return the `response` of its reply.

        Opens the channel for this one command and closes it again. Raises
        `SamstreamConnectionError` when the TV does not accept it and
        `SamstreamError` when it answers with anything but 100.
        """
        try:
            async with asyncio.timeout(READY_TIMEOUT):
                ws = await self._session.ws_connect(
                    self._url, ssl=False, heartbeat=None
                )
        except (aiohttp.ClientError, OSError, TimeoutError) as err:
            msg = f"Cannot open the settings channel on {self._host}:{WS_PORT_SECURE}"
            raise SamstreamConnectionError(msg) from err
        try:
            await self._wait_ready(ws)
            seq_id = f"samstream.{uuid.uuid4().hex[:12]}"
            await ws.send_json(
                {
                    "method": "ms.channel.emit",
                    "params": {
                        "event": SETTINGS_EVENT,
                        "to": "host",
                        "data": json.dumps(
                            {
                                "version": "0.2",
                                "id": command_id,
                                "seqId": seq_id,
                                "lastUpdated": "",
                                "params": params or {},
                                "timeout": int(REPLY_TIMEOUT * 1000),
                            }
                        ),
                    },
                }
            )
            try:
                async with asyncio.timeout(REPLY_TIMEOUT):
                    while True:
                        message = self._message(await self._receive(ws))
                        if message is None or message.get("seqId") != seq_id:
                            continue
                        if message.get("statusCode") != _OK:
                            code = message.get("statusCode")
                            msg = f"{self._host} refused {command_id} ({code})"
                            raise SamstreamError(msg)
                        return message.get("response")
            except TimeoutError as err:
                msg = f"No answer to {command_id} from {self._host}"
                raise SamstreamTimeoutError(msg) from err
        finally:
            with contextlib.suppress(aiohttp.ClientError, OSError):
                await ws.close()

    async def read_sources(self) -> tuple[TvSource, ...]:
        """List the TV's inputs with the names it shows (`get.extsources`)."""
        return parse_sources(await self.command(_SOURCES))

    async def launch_source(self, source_id: str) -> None:
        """Switch to an input by the id from `read_sources`."""
        await self.command(_LAUNCH_SOURCE, {"requestId": source_id})

    async def _receive(self, ws: aiohttp.ClientWebSocketResponse) -> dict[str, Any]:
        incoming = await ws.receive()
        if incoming.type in (
            aiohttp.WSMsgType.CLOSE,
            aiohttp.WSMsgType.CLOSING,
            aiohttp.WSMsgType.CLOSED,
            aiohttp.WSMsgType.ERROR,
        ):
            msg = f"The settings channel to {self._host} closed"
            raise SamstreamConnectionError(msg)
        if incoming.type is not aiohttp.WSMsgType.TEXT:
            return {}
        try:
            frame = json.loads(incoming.data)
        except ValueError:
            return {}
        if not isinstance(frame, dict):
            return {}
        if frame.get("event") == "ms.channel.unauthorized":
            msg = f"{self._host} refused the settings channel (pairing revoked)"
            raise SamstreamAuthError(msg)
        return frame

    async def _wait_ready(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Wait for our own `ms.channel.connect`, then its `ms.channel.ready`.

        Some TVs (a 2022 Q70BA, issue #9) never send `ms.channel.ready`. If
        `connect` came and `ready` does not within a few seconds, go on: the
        request is harmless and a TV that is not ready simply does not answer.
        Every event name is logged (never its data, which holds the token).
        """
        connected = False
        seen: list[str] = []
        deadline = READY_TIMEOUT
        try:
            async with asyncio.timeout(deadline):
                while True:
                    try:
                        frame = await asyncio.wait_for(
                            self._receive(ws),
                            _READY_GRACE if connected else deadline,
                        )
                    except TimeoutError:
                        if connected:
                            _LOGGER.debug(
                                "%s sent no ms.channel.ready after connect "
                                "(events: %s); asking anyway",
                                self._host,
                                seen,
                            )
                            return
                        raise
                    event = frame.get("event")
                    if event:
                        seen.append(str(event))
                    if event == "ms.channel.connect":
                        connected = True
                        self._report_token(frame)
                    elif event == "ms.channel.ready" and connected:
                        return
        except TimeoutError as err:
            _LOGGER.debug(
                "Settings channel on %s timed out; events seen: %s", self._host, seen
            )
            msg = f"The settings channel on {self._host} never became ready"
            raise SamstreamTimeoutError(msg) from err

    def _report_token(self, frame: dict[str, Any]) -> None:
        data = frame.get("data")
        token = data.get("token") if isinstance(data, dict) else None
        if isinstance(token, str) and token and self._on_token is not None:
            self._on_token(token)

    @staticmethod
    def _message(frame: dict[str, Any]) -> dict[str, Any] | None:
        """Return the decoded `data` of a settings-channel event, else None."""
        if frame.get("event") != SETTINGS_EVENT:
            return None
        data = frame.get("data")
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                return None
        return data if isinstance(data, dict) else None

    async def _wait_reply(
        self, ws: aiohttp.ClientWebSocketResponse, seq_id: str
    ) -> dict[str, TvSetting]:
        try:
            async with asyncio.timeout(REPLY_TIMEOUT):
                while True:
                    message = self._message(await self._receive(ws))
                    if message is None or message.get("seqId") != seq_id:
                        continue
                    if message.get("statusCode") != _OK:
                        code = message.get("statusCode")
                        msg = f"{self._host} refused to list its settings ({code})"
                        raise SamstreamError(msg)
                    return parse_tiles(message.get("response"))
        except TimeoutError as err:
            msg = f"No settings from {self._host}"
            raise SamstreamTimeoutError(msg) from err

    async def _collect_updates(
        self, ws: aiohttp.ClientWebSocketResponse
    ) -> dict[str, TvSetting]:
        """Merge `event.setting.update` tiles until the TV goes quiet."""
        updates: dict[str, TvSetting] = {}
        now = time.monotonic()
        limit = now + COLLECT_LIMIT
        quiet_until = now + QUIET
        while (left := min(limit, quiet_until) - time.monotonic()) > 0:
            try:
                async with asyncio.timeout(left):
                    frame = await self._receive(ws)
            except TimeoutError:
                break
            except SamstreamConnectionError:
                break  # the TV closed after answering: keep what arrived
            message = self._message(frame)
            if message is None or message.get("id") != _UPDATE:
                continue
            quiet_until = time.monotonic() + QUIET
            response = message.get("response")
            if isinstance(response, dict):
                _merge(updates, parse_tiles(response.get("updateElement")))
        return updates
