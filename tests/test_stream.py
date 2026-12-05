"""play_stream / stop_stream and the WebSocket relay to the TV."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
import voluptuous as vol
from aiohttp import web
from aiosamstream import SAMSTREAM_APP_ID, SamstreamConnectionError
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import (
    ClientSessionGenerator,
    WebSocketGenerator,
)

from custom_components.samstream import stream_relay
from custom_components.samstream.const import CONF_TV_SECRET, DOMAIN
from custom_components.samstream.stream_relay import (
    _INPUT_OPTIONS,
    _NO_SOUND,
    _allowed,
    _copy_is_safe,
    _ffmpeg_input,
    _ffmpeg_said,
    async_publish_stream,
    camera_input_options,
    ffmpeg_args,
    mjpeg_args,
    mse_codec,
    stream_name,
    transcode_args,
    video_size,
)
from custom_components.samstream.tv_session import session_answer, signal_playing

from .conftest import YOUTUBE, client_is_the_tv

# `hass_client_no_auth` drives the relay views (real WebSocket upgrades), not
# the `enable_socket` marker: HA's plugin re-disables sockets after the marker.
pytestmark = pytest.mark.usefixtures("socket_enabled")

TV = "media_player.65_neo_qled_8k"
RTSP = "rtsp://user:pass@192.168.1.6:554/Streaming/channels/101"


def box(kind: bytes, payload: bytes = b"") -> bytes:
    return (8 + len(payload)).to_bytes(4, "big") + kind + payload


# fMP4 as ffmpeg writes it: ftyp + moov (H.264 High 4.1 in avcC, TV-safe), then
# fragments. UNSAFE_MOOV is a camera at Level 5.0 - not in the TV's accepted
# set (tv-app/src/mse.ts VIDEO_CODECS) - which `_serve` transcodes instead of
# copying (see stream_relay._TV_SAFE_AVC_CODECS).
FTYP = box(b"ftyp", b"isom")
MOOV = box(b"moov", box(b"avcC", bytes([1, 0x64, 0x00, 0x29, 0xFF])))
UNSAFE_MOOV = box(b"moov", box(b"avcC", bytes([1, 0x64, 0x00, 0x32, 0xFF])))
MOOF, MDAT = box(b"moof", b"m" * 4), box(b"mdat", b"frame")
SOUND_MOOV = box(
    b"moov", box(b"avcC", bytes([1, 0x64, 0x00, 0x29, 0xFF])) + box(b"mp4a")
)
# What a TV that can play sound offers.
SOUND_OFFER = json.dumps({"type": "mse", "value": "avc1.640029,mp4a.40.2"})


def moof(track: int) -> bytes:
    """A fragment header with samples for one track (1 picture, 2 sound)."""
    return box(b"moof", box(b"tfhd", bytes(4) + track.to_bytes(4, "big")))


SUBPROCESS = "custom_components.samstream.stream_relay.asyncio.create_subprocess_exec"


class FakeFfmpeg:
    """Stands in for the ffmpeg process: writes `output`, then waits to be killed."""

    def __init__(self, output: bytes) -> None:
        self.output = output
        self.args: tuple[str, ...] = ()
        self.killed = asyncio.Event()

    async def __call__(self, *args: str, **_kwargs: Any) -> Any:
        self.args = args
        stdout = asyncio.StreamReader()
        stdout.feed_data(self.output)

        async def wait() -> int:
            await self.killed.wait()
            return -9

        return SimpleNamespace(stdout=stdout, kill=self.killed.set, wait=wait)


class RecordingSocket(web.WebSocketResponse):
    """The relay's server-side socket, kept so a test can wait for its close."""

    opened: list[web.WebSocketResponse] = []

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        RecordingSocket.opened.append(self)


@pytest.fixture
def server_sockets() -> AsyncIterator[list[web.WebSocketResponse]]:
    RecordingSocket.opened = []
    with patch(
        "custom_components.samstream.stream_relay.web.WebSocketResponse",
        RecordingSocket,
    ):
        yield RecordingSocket.opened


async def server_closed(sockets: list[web.WebSocketResponse]) -> None:
    """Wait until the relay finished its side of the close handshake."""
    async with asyncio.timeout(5):
        while not sockets or not all(s.closed for s in sockets):  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        await asyncio.sleep(0)


@pytest.fixture(autouse=True)
def forget_silent_sources() -> None:
    _NO_SOUND.clear()


@pytest.fixture(autouse=True)
async def internal_url(hass: HomeAssistant) -> None:
    await async_process_ha_core_config(
        hass, {"internal_url": "http://192.168.1.5:8123"}
    )


def launched_payload(hass: HomeAssistant, tv: MagicMock) -> dict[str, Any]:
    """The command queued for the app, after a plain REST launch."""
    tv.launch_app.assert_awaited_with(SAMSTREAM_APP_ID)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    command = session_answer(hass, entry, 0)["command"]
    assert command is not None
    return command


async def test_play_camera(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Front door"})
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.door", "message": "شخص عند الباب"},
            blocking=True,
        )

    name = stream_name(RTSP)
    payload = launched_payload(hass, mock_tv)
    secret = setup_entry.data[CONF_TV_SECRET]
    assert payload == {
        "action": "play",
        "stream": {
            "label": "Front door",
            "url": f"ws://192.168.1.5:8123/api/samstream/tv/{secret}/stream/{name}",
            "type": "mse",
        },
        "message": "شخص عند الباب",
        "text_position": "bottom",
        "text_size": "large",
    }
    # No credentials in what the TV receives.
    assert "pass" not in json.dumps(payload)


async def test_play_camera_fit_and_no_hud(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    """`fit` and `hud: false` reach the app inside the stream, only when given."""
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Front door"})
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {
                "entity_id": TV,
                "camera": "camera.door",
                "fit": "cover",
                "hud": False,
            },
            blocking=True,
        )

    stream = launched_payload(hass, mock_tv)["stream"]
    assert stream["fit"] == "cover"
    assert stream["hud"] is False


async def test_play_camera_rejects_unknown_fit(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.door", "fit": "stretch"},
            blocking=True,
        )


@pytest.mark.usefixtures("setup_entry")
async def test_play_camera_and_wake_tv(hass: HomeAssistant, mock_tv: MagicMock) -> None:
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    coordinator.async_set_updated_data(
        type(coordinator.data)(is_on=False, info=coordinator.data.info)
    )
    mock_tv.is_on = AsyncMock(side_effect=[False, True])
    with (
        patch("custom_components.samstream.media_player.asyncio.sleep", AsyncMock()),
        patch(
            "custom_components.samstream.media_player.async_get_stream_source",
            AsyncMock(return_value=RTSP),
        ),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate", "label": "Gate"},
            blocking=True,
        )

    mock_tv.power_on.assert_awaited_once()
    assert launched_payload(hass, mock_tv)["stream"]["label"] == "Gate"


@pytest.mark.parametrize("was_on", [True, False])
@pytest.mark.usefixtures("setup_entry")
async def test_samstream_shows_as_soon_as_it_is_launched(
    hass: HomeAssistant,
    mock_tv: MagicMock,
    was_on: bool,  # noqa: FBT001
) -> None:
    """No wait for a poll, even while the TV still names the app underneath."""
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    coordinator.async_set_updated_data(
        replace(
            coordinator.data,
            is_on=was_on,
            app_id=YOUTUBE.app_id if was_on else None,
            app_name="YouTube" if was_on else None,
        )
    )
    mock_tv.foreground_app = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    mock_tv.app_status = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    mock_tv.is_on = AsyncMock(return_value=True)
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate", "corner": False},
            blocking=True,
        )

    state = hass.states.get(TV)
    assert state.state == "on"
    assert state.attributes["app_id"] == SAMSTREAM_APP_ID
    assert state.attributes["app_name"] == "Samstream"


@pytest.mark.usefixtures("setup_entry")
async def test_debug_log_times_each_step_without_secrets(
    hass: HomeAssistant, mock_tv: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    logger = "custom_components.samstream.media_player"
    caplog.set_level(logging.DEBUG, logger=logger)
    mock_tv.foreground_app = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    mock_tv.app_status = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate"},
            blocking=True,
        )
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    seq = session_answer(hass, entry, 0)["seq"]
    async_dispatcher_send(hass, signal_playing(entry.entry_id), seq)
    await hass.async_block_till_done()

    text = "\n".join(r.getMessage() for r in caplog.records if r.name == logger)
    for step in (
        "play_stream of camera.gate started",
        "camera stream source took",
        "stream publish took",
        "foreground check took",
        "notifier start took",
        "corner attempt took",
        "playing or paused check took",
        "pause key took",
        "remember screen took",
        "launch took",
        "play_stream done, full screen, after",
        "first frame on the TV after",
    ):
        assert step in text
    assert entry.data[CONF_TV_SECRET] not in text
    assert "rtsp://" not in text
    assert "ws://" not in text
    assert "http://" not in text


@pytest.mark.usefixtures("setup_entry")
async def test_tv_does_not_wake(hass: HomeAssistant, mock_tv: MagicMock) -> None:
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    coordinator.async_set_updated_data(
        type(coordinator.data)(is_on=False, info=coordinator.data.info)
    )
    mock_tv.is_on = AsyncMock(return_value=False)
    with (
        patch("custom_components.samstream.media_player.asyncio.sleep", AsyncMock()),
        patch(
            "custom_components.samstream.media_player.async_get_stream_source",
            AsyncMock(return_value=RTSP),
        ),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate"},
            blocking=True,
        )
    assert err.value.translation_key == "tv_did_not_wake"
    mock_tv.launch_app.assert_not_awaited()


@pytest.mark.usefixtures("setup_entry")
async def test_camera_without_stream(hass: HomeAssistant) -> None:
    with (
        patch(
            "custom_components.samstream.media_player.async_get_stream_source",
            AsyncMock(return_value=None),
        ),
        pytest.raises(ServiceValidationError) as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.none"},
            blocking=True,
        )
    assert err.value.translation_key == "camera_no_stream"


@pytest.mark.usefixtures("setup_entry")
async def test_stop_stream(hass: HomeAssistant, mock_tv: MagicMock) -> None:
    await hass.services.async_call(
        DOMAIN, "stop_stream", {"entity_id": TV}, blocking=True
    )
    mock_tv.close_app.assert_awaited_once_with(SAMSTREAM_APP_ID)


async def open_relay(
    hass: HomeAssistant, mock_tv: MagicMock, hass_client_no_auth: ClientSessionGenerator
) -> tuple[Any, str]:
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate"},
            blocking=True,
        )
    path = launched_payload(hass, mock_tv)["stream"]["url"].split("8123", 1)[1]
    client_is_the_tv(hass, hass.config_entries.async_entries(DOMAIN)[0])
    return await hass_client_no_auth(), path


async def test_relay(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    client, path = await open_relay(hass, mock_tv, hass_client_no_auth)
    ffmpeg = FakeFfmpeg(FTYP + MOOV + MOOF + MDAT)

    with patch(
        "custom_components.samstream.stream_relay.asyncio.create_subprocess_exec",
        ffmpeg,
    ):
        async with client.ws_connect(path) as socket:
            await socket.send_str(json.dumps({"type": "mse", "value": "avc1.640029"}))
            hello = await socket.receive_json(timeout=5)
            init = await socket.receive_bytes(timeout=5)
            fragment = await socket.receive_bytes(timeout=5)
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)

    assert hello == {"type": "mse", "value": 'video/mp4; codecs="avc1.640029"'}
    assert init == FTYP + MOOV
    assert fragment == MOOF + MDAT
    # ffmpeg opens the camera's own source directly - no go2rtc restream.
    assert RTSP in ffmpeg.args
    assert "copy" in ffmpeg.args  # a TV-safe codec: remux only, never transcode


async def test_relay_transcodes_a_codec_the_tv_cannot_play(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    """A copy at an unsupported level (e.g. 5.0) gets transcoded, once."""
    client, path = await open_relay(hass, mock_tv, hass_client_no_auth)
    outputs = [FTYP + UNSAFE_MOOV + MOOF + MDAT, FTYP + MOOV + MOOF + MDAT]
    calls: list[tuple[str, ...]] = []
    killed = [asyncio.Event(), asyncio.Event()]

    async def fake_exec(*args: str, **_kwargs: Any) -> Any:
        index = len(calls)
        calls.append(args)
        stdout = asyncio.StreamReader()
        stdout.feed_data(outputs[index])
        event = killed[index]

        async def wait() -> int:
            await event.wait()
            return -9

        return SimpleNamespace(stdout=stdout, kill=event.set, wait=wait)

    with patch(SUBPROCESS, fake_exec):
        async with client.ws_connect(path) as socket:
            await socket.send_str(json.dumps({"type": "mse"}))
            hello = await socket.receive_json(timeout=5)
            init = await socket.receive_bytes(timeout=5)
            fragment = await socket.receive_bytes(timeout=5)
        await asyncio.wait_for(killed[1].wait(), 5)

    assert hello == {"type": "mse", "value": 'video/mp4; codecs="avc1.640029"'}
    assert init == FTYP + MOOV
    assert fragment == MOOF + MDAT
    assert len(calls) == 2
    assert "copy" in calls[0]
    assert "copy" not in calls[1]
    assert "libx264" in calls[1]
    assert killed[0].is_set()  # the first (unsafe-codec) process was killed


async def test_relay_plays_sound_as_aac(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    client, path = await open_relay(hass, mock_tv, hass_client_no_auth)
    first = moof(1) + MDAT + moof(2) + MDAT
    ffmpeg = FakeFfmpeg(FTYP + SOUND_MOOV + first)

    with patch(SUBPROCESS, ffmpeg):
        async with client.ws_connect(path) as socket:
            await socket.send_str(SOUND_OFFER)
            hello = await socket.receive_json(timeout=5)
            init = await socket.receive_bytes(timeout=5)
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)

    assert hello["value"] == 'video/mp4; codecs="avc1.640029,mp4a.40.2"'
    # The fragments read while waiting for both tracks are not lost.
    assert init == FTYP + SOUND_MOOV + first
    assert "0:a:0?" in ffmpeg.args
    assert "aac" in ffmpeg.args
    assert "asetpts=PTS-STARTPTS" in ffmpeg.args


async def test_relay_leaves_sound_out_when_switched_off(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    hass.config_entries.async_update_entry(setup_entry, options={"camera_sound": False})
    await hass.async_block_till_done()
    client, path = await open_relay(hass, mock_tv, hass_client_no_auth)
    ffmpeg = FakeFfmpeg(FTYP + MOOV + MOOF + MDAT)

    with patch(SUBPROCESS, ffmpeg):
        async with client.ws_connect(path) as socket:
            await socket.send_str(SOUND_OFFER)
            await socket.receive_json(timeout=5)
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)

    assert "0:a:0?" not in ffmpeg.args


async def test_relay_drops_sound_that_never_starts(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    client, path = await open_relay(hass, mock_tv, hass_client_no_auth)
    with_sound = FakeFfmpeg(FTYP + SOUND_MOOV + moof(1) + MDAT)
    silent = FakeFfmpeg(FTYP + MOOV + MOOF + MDAT)
    processes = [with_sound, silent]

    async def fake_exec(*args: str, **kwargs: Any) -> Any:
        return await processes.pop(0)(*args, **kwargs)

    with (
        patch(SUBPROCESS, fake_exec),
        patch("custom_components.samstream.stream_relay._AUDIO_START_TIMEOUT", 0.1),
    ):
        async with client.ws_connect(path) as socket:
            await socket.send_str(SOUND_OFFER)
            hello = await socket.receive_json(timeout=5)
            init = await socket.receive_bytes(timeout=5)
        await asyncio.wait_for(silent.killed.wait(), 5)

    assert hello["value"] == 'video/mp4; codecs="avc1.640029"'
    assert init == FTYP + MOOV
    assert with_sound.killed.is_set()
    assert "0:a:0?" not in silent.args

    # The next opening does not wait for the sound again.
    again = FakeFfmpeg(FTYP + MOOV + MOOF + MDAT)
    with patch(SUBPROCESS, again):
        async with client.ws_connect(path) as socket:
            await socket.send_str(SOUND_OFFER)
            await socket.receive_json(timeout=5)
        await asyncio.wait_for(again.killed.wait(), 5)
    assert "0:a:0?" not in again.args


@pytest.mark.usefixtures("server_sockets")
async def test_relay_reports_unplayable_video(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    client, path = await open_relay(hass, mock_tv, hass_client_no_auth)
    ffmpeg = FakeFfmpeg(FTYP + box(b"moov", box(b"mp4v")))

    with patch(
        "custom_components.samstream.stream_relay.asyncio.create_subprocess_exec",
        ffmpeg,
    ):
        async with client.ws_connect(path) as socket:
            await socket.send_str(json.dumps({"type": "mse"}))
            answer = await socket.receive_json(timeout=5)
            closed = await socket.receive(timeout=5)

    await server_closed(RecordingSocket.opened)
    assert answer["type"] == "error"
    assert closed.type is aiohttp.WSMsgType.CLOSE


@pytest.mark.usefixtures("server_sockets")
async def test_relay_needs_the_mse_request(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    client, path = await open_relay(hass, mock_tv, hass_client_no_auth)
    ffmpeg = AsyncMock()

    with patch(
        "custom_components.samstream.stream_relay.asyncio.create_subprocess_exec",
        ffmpeg,
    ):
        async with client.ws_connect(path) as socket:
            await socket.send_str("not json")
            closed = await socket.receive(timeout=5)

    await server_closed(RecordingSocket.opened)
    assert closed.type is aiohttp.WSMsgType.CLOSE
    ffmpeg.assert_not_called()


async def test_relay_rejects_wrong_secret_and_unknown_stream(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate"},
            blocking=True,
        )
    secret = setup_entry.data[CONF_TV_SECRET]
    client_is_the_tv(hass, setup_entry)
    client = await hass_client_no_auth()
    name = stream_name(RTSP)

    wrong = await client.get(f"/api/samstream/tv/nope/stream/{name}")
    assert wrong.status == 404
    unknown = await client.get(f"/api/samstream/tv/{secret}/stream/samstream_other")
    assert unknown.status == 404


async def test_session_view(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate", "label": "Gate"},
            blocking=True,
        )
    secret = setup_entry.data[CONF_TV_SECRET]
    client_is_the_tv(hass, setup_entry)
    client = await hass_client_no_auth()

    first = await (
        await client.get(f"/api/samstream/tv/{secret}/session?since=0")
    ).json()
    assert first["settings"] == {"language": "auto", "theme": "light", "cameras": []}
    assert first["command"]["action"] == "play"
    assert first["command"]["stream"]["label"] == "Gate"

    seen = await (
        await client.get(f"/api/samstream/tv/{secret}/session?since={first['seq']}")
    ).json()
    assert seen["command"] is None

    await hass.services.async_call(
        DOMAIN, "stop_stream", {"entity_id": TV}, blocking=True
    )
    stop = await (
        await client.get(f"/api/samstream/tv/{secret}/session?since={first['seq']}")
    ).json()
    assert stop["command"] == {"action": "stop"}
    assert stop["seq"] == first["seq"] + 1

    assert (await client.get("/api/samstream/tv/nope/session")).status == 404

    reports: list[int] = []
    async_dispatcher_connect(hass, signal_playing(setup_entry.entry_id), reports.append)
    await client.get(f"/api/samstream/tv/{secret}/session?since=9&playing=7")
    await client.get(f"/api/samstream/tv/{secret}/session?since=x&playing=y")
    assert reports == [7]


async def test_old_command_expires(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate"},
            blocking=True,
        )
    later = time.monotonic() + 600
    with patch(
        "custom_components.samstream.tv_session.time.monotonic", return_value=later
    ):
        assert session_answer(hass, setup_entry, 0)["command"] is None


def test_mse_codec() -> None:
    assert mse_codec(MOOV) == "avc1.640029"
    assert mse_codec(UNSAFE_MOOV) == "avc1.640032"
    assert mse_codec(box(b"moov", box(b"hvcC"))).startswith("hvc1.")
    with pytest.raises(ValueError, match="no H"):
        mse_codec(box(b"moov"))


@pytest.mark.usefixtures("setup_entry")
async def test_launch_retries_while_tv_does_not_answer(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    mock_tv.launch_app = AsyncMock(
        side_effect=[
            SamstreamConnectionError("down"),
            SamstreamConnectionError("down"),
            None,
        ]
    )
    with (
        patch("custom_components.samstream.media_player.asyncio.sleep", AsyncMock()),
        patch(
            "custom_components.samstream.media_player.async_get_stream_source",
            AsyncMock(return_value=RTSP),
        ),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate"},
            blocking=True,
        )
    assert mock_tv.launch_app.await_count == 3


@pytest.mark.usefixtures("setup_entry")
async def test_launch_gives_up(hass: HomeAssistant, mock_tv: MagicMock) -> None:
    mock_tv.launch_app = AsyncMock(side_effect=SamstreamConnectionError("down"))
    with (
        patch("custom_components.samstream.media_player.asyncio.sleep", AsyncMock()),
        patch(
            "custom_components.samstream.media_player.async_get_stream_source",
            AsyncMock(return_value=RTSP),
        ),
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate"},
            blocking=True,
        )
    assert mock_tv.launch_app.await_count == 5


async def test_one_camera_on_two_tvs(hass: HomeAssistant) -> None:
    """The second TV must not take the stream away from the first."""
    tvs = []
    for secret in ("secret-living-room", "secret-bedroom"):
        entry = MockConfigEntry(domain=DOMAIN, data={CONF_TV_SECRET: secret})
        entry.add_to_hass(hass)
        tvs.append(entry)
    names = {await async_publish_stream(hass, entry, RTSP) for entry in tvs}

    assert names == {stream_name(RTSP)}
    name = names.pop()
    assert _allowed(hass, name, "secret-living-room")
    assert _allowed(hass, name, "secret-bedroom")
    assert not _allowed(hass, name, "secret-other")


@pytest.mark.parametrize(
    ("fit", "expected"),
    [
        ("contain", "scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:"),
        ("cover", "scale=480:270:force_original_aspect_ratio=increase,crop=480:270"),
        ("fill", "fps=8,scale=480:270"),
        ("unknown", "force_original_aspect_ratio=decrease,pad=480:270:"),
    ],
)
def test_mjpeg_args_fit(fit: str, expected: str) -> None:
    args = mjpeg_args("rtsp://cam", (480, 270), fit)
    assert expected in args[args.index("-vf") + 1]
    if fit == "fill":
        assert "pad=" not in args[args.index("-vf") + 1]


@pytest.mark.parametrize(
    ("source", "rtsp"),
    [
        ("rtsp://cam/stream", True),
        ("RTSPS://cam/stream", True),
        ("https://eufy.example/live.ts?token=abc", False),
        ("http://cam/video.mjpg", False),
    ],
)
def test_rtsp_transport_only_for_rtsp(source: str, *, rtsp: bool) -> None:
    for args in (
        mjpeg_args(source, (480, 270), "contain"),
        ffmpeg_args(source),
        transcode_args(source),
    ):
        assert ("-rtsp_transport" in args) is rtsp
        assert args[args.index("-i") + 1] == source


def test_camera_input_options_go_before_the_input() -> None:
    """Raw H.264 (Eufy) is opened with wallclock timestamps, as Home Assistant does."""
    source = "http://gateway/api/cameras/X/live.h264?access_token=t"
    _INPUT_OPTIONS[source] = ["-use_wallclock_as_timestamps", "1"]
    try:
        for args in (
            mjpeg_args(source, (480, 270), "contain"),
            ffmpeg_args(source),
            transcode_args(source),
        ):
            at = args.index("-use_wallclock_as_timestamps")
            assert args[at + 1] == "1"
            assert at < args.index("-i")
    finally:
        del _INPUT_OPTIONS[source]
    assert "-use_wallclock_as_timestamps" not in ffmpeg_args(source)


def test_camera_input_options_read_the_entity(hass: HomeAssistant) -> None:
    camera = MagicMock(stream_options={"use_wallclock_as_timestamps": True})
    with patch(
        "custom_components.samstream.stream_relay.get_camera_from_entity_id",
        return_value=camera,
    ):
        assert camera_input_options(hass, "camera.x") == [
            "-use_wallclock_as_timestamps",
            "1",
        ]
        camera.stream_options = {}
        assert camera_input_options(hass, "camera.x") == []
    with patch(
        "custom_components.samstream.stream_relay.get_camera_from_entity_id",
        side_effect=HomeAssistantError,
    ):
        assert camera_input_options(hass, "camera.x") == []


def test_video_size_from_the_init_segment() -> None:
    header = bytes(76)  # the fields before width and height
    tkhd = (
        (92).to_bytes(4, "big")
        + b"tkhd"
        + header[:76]
        + (1440 << 16).to_bytes(4, "big")
        + (1080 << 16).to_bytes(4, "big")
    )
    assert video_size(b"moov" + tkhd) == (1440, 1080)
    assert video_size(b"moov") is None


def _init_with_size(width: int, height: int) -> bytes:
    tkhd = (
        (92).to_bytes(4, "big")
        + b"tkhd"
        + bytes(76)
        + (width << 16).to_bytes(4, "big")
        + (height << 16).to_bytes(4, "big")
    )
    return b"moov" + tkhd


@pytest.mark.parametrize(
    ("codec", "size", "safe"),
    [
        ("avc1.640033", (3840, 2160), True),
        ("avc1.640029", (1920, 1080), True),
        # A portrait doorbell labelled level 5.1 went black: too tall for the TV.
        ("avc1.640033", (1600, 2200), False),
        ("avc1.640033", (4608, 2592), False),
        ("avc1.640032", (1920, 1080), False),
        ("avc1.640033", None, True),
    ],
)
def test_copy_only_when_the_tv_can_decode_the_size(
    codec: str, size: tuple[int, int] | None, *, safe: bool
) -> None:
    init = _init_with_size(*size) if size else b"moov"
    assert _copy_is_safe(codec, init) is safe


def test_ffmpeg_notes_split_input_from_trouble() -> None:
    process = SimpleNamespace(
        samstream_head=(
            b"[info] Input #0, h264, from 'http://x/live.h264':\n"
            b"[info]   Stream #0:0: Video: h264 (High), yuv420p, 2560x1920, 15 fps\n"
        ),
        samstream_tail=b"[info] Output #0, mp4\n[error] Connection reset by peer\n",
    )
    assert "2560x1920" in _ffmpeg_input(process)
    assert "h264" in _ffmpeg_input(process)
    assert _ffmpeg_said(process) == "[error] Connection reset by peer"


@pytest.mark.parametrize("audio", [False, True])
def test_transcode_fits_video_for_the_tv(*, audio: bool) -> None:
    """A 2K camera must be scaled down to 1080p 4:2:0 or the TV shows black."""
    args = transcode_args("http://cam/live.h264", audio=audio)
    vf = args[args.index("-vf") + 1]
    assert "min(1920,iw)" in vf
    assert "min(1080,ih)" in vf
    assert vf.endswith("format=yuv420p")
    assert vf.startswith("setpts=PTS-STARTPTS,") is audio
    assert args.count("-vf") == 1


async def test_mjpeg_relay(  # noqa: PLR0913, PLR0917
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
    no_notifier: dict[str, AsyncMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    no_notifier["show"].return_value = True
    with patch(
        "custom_components.samstream.media_player.async_get_stream_source",
        AsyncMock(return_value=RTSP),
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate", "corner_size": "small"},
            blocking=True,
        )
    mock_tv.launch_app.assert_not_called()
    url = no_notifier["show"].await_args.args[3]["url"]
    path = url.split("8123", 1)[1]
    assert path.startswith("/api/samstream/corner/")
    assert setup_entry.data[CONF_TV_SECRET] not in url
    client_is_the_tv(hass, setup_entry)
    client = await hass_client_no_auth()
    frames = b"--ffmpeg\r\nContent-type: image/jpeg\r\nContent-length: 3\r\n\r\nJPG\r\n"
    ffmpeg = FakeFfmpeg(frames)

    with patch(SUBPROCESS, ffmpeg):
        response = await client.get(path)
        assert response.status == 200
        boundary = "multipart/x-mixed-replace;boundary=ffmpeg"
        assert response.headers["Content-Type"] == boundary
        assert (await response.content.read(len(frames))) == frames
        response.close()
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)
    assert "-q:v" in ffmpeg.args  # pictures: the one path that transcodes
    assert any("scale=480:270" in arg for arg in ffmpeg.args)

    wrong = await client.get("/api/samstream/corner/nope")
    assert wrong.status == 404

    # A reconnect says why the TV dropped the last connection; it is logged.
    ffmpeg = FakeFfmpeg(frames)
    with patch(SUBPROCESS, ffmpeg), caplog.at_level("DEBUG"):
        noted = await client.get(f"{path}?note=read 1 pictures, then: stream ended")
        assert (await noted.content.read(len(frames))) == frames
        noted.close()
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)
    assert "read 1 pictures, then: stream ended" in caplog.text


async def test_reconnect_asks_the_camera_for_a_new_source(hass: HomeAssistant) -> None:
    # ruff: noqa: SLF001

    name = "samstream_test"
    hass.data[stream_relay._SOURCES] = {name: "http://gw/live?token=old"}
    hass.data[stream_relay._CAMERA_OF] = {name: "camera.door"}
    hass.data[stream_relay._OPENED] = set()

    with patch(
        "custom_components.samstream.stream_relay.async_get_stream_source",
        AsyncMock(return_value="http://gw/live?token=new"),
    ) as fresh:
        first = await stream_relay._current_source(hass, name)
        second = await stream_relay._current_source(hass, name)

    assert first == "http://gw/live?token=old"  # the first open uses what was published
    assert second == "http://gw/live?token=new"  # a reconnect gets a new one
    assert fresh.await_count == 1
    assert hass.data[stream_relay._SOURCES][name] == "http://gw/live?token=new"


@pytest.fixture
def diagnose_patched() -> Iterator[dict[str, Any]]:
    """diagnose_camera with the camera and every ffmpeg run faked."""
    ran = {"ended_by": "time limit", "parts": 3}
    with (
        patch(
            "custom_components.samstream.diagnose.async_get_stream_source",
            AsyncMock(return_value="http://gw/live.h264?token=x"),
        ),
        patch(
            "custom_components.samstream.diagnose._read_run",
            AsyncMock(return_value=ran),
        ),
        patch(
            "custom_components.samstream.diagnose._plain_run",
            AsyncMock(return_value={"frames_decoded": 90}),
        ),
    ):
        yield ran


async def test_diagnose_camera_runs_every_test(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    diagnose_patched: dict[str, Any],
) -> None:
    result = await hass.services.async_call(
        DOMAIN,
        "diagnose_camera",
        {"camera": "camera.door", "seconds": 2},
        blocking=True,
        return_response=True,
    )

    assert result is not None
    assert result["camera"] == "camera.door"
    assert "token=x" not in result["source"]
    assert result["1_corner_picture"] == diagnose_patched
    assert result["6_plain_decode_without_options"] == {"frames_decoded": 90}


@pytest.mark.parametrize(
    ("service_data", "target"),
    [
        # Issue #15 (HA 2026.12): "not a valid option at 'entity_id'. Got None".
        ({"camera": "camera.door", "seconds": 2, "entity_id": None}, None),
        ({"camera": "camera.door", "seconds": 2}, {"entity_id": None}),
        ({"camera": "camera.door", "seconds": 2}, {"entity_id": [], "area_id": []}),
        (
            {"camera": "camera.door", "seconds": 2, "metadata": {}},
            {"device_id": None, "floor_id": None, "label_id": None},
        ),
    ],
)
@pytest.mark.usefixtures("setup_entry")
async def test_diagnose_camera_from_the_actions_page(
    hass: HomeAssistant,
    diagnose_patched: dict[str, Any],
    hass_ws_client: WebSocketGenerator,
    service_data: dict[str, Any],
    target: dict[str, Any] | None,
) -> None:
    """The action has no target, yet the Actions page can send target keys."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "call_service",
            "domain": DOMAIN,
            "service": "diagnose_camera",
            "service_data": service_data,
            **({"target": target} if target is not None else {}),
            "return_response": True,
        }
    )
    answer = await client.receive_json()

    assert answer["success"], answer
    assert answer["result"]["response"]["camera"] == "camera.door"
    assert answer["result"]["response"]["1_corner_picture"] == diagnose_patched


async def test_diagnose_camera_still_refuses_a_misspelt_field(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            "diagnose_camera",
            {"camera": "camera.door", "secounds": 2},
            blocking=True,
            return_response=True,
        )
