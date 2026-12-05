"""TV routes answer only the TV itself; corner picture addresses are one-off."""

import asyncio
import json
import logging
import socket
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from multidict import CIMultiDict
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.samstream.const import CONF_TV_SECRET, DOMAIN
from custom_components.samstream.stream_relay import (
    _PREVIEWS,
    CORNER_PREVIEW_GRACE,
    stream_name,
)
from custom_components.samstream.tv_peer import (
    async_from_tv,
    normalize_address,
    peer_address,
)
from custom_components.samstream.tv_session import signal_closed, signal_playing

from .conftest import HOST, TEST_CLIENT, YOUTUBE, client_is_the_tv
from .test_stream import FTYP, RTSP, SUBPROCESS, TV, FakeFfmpeg, box

pytestmark = pytest.mark.usefixtures("socket_enabled")

PLAYER = "custom_components.samstream.media_player"
FRAMES = b"--ffmpeg\r\nContent-type: image/jpeg\r\nContent-length: 3\r\n\r\nJPG\r\n"
# What a proxy in front of Home Assistant would add for the TV's own address.
FORWARDED = {"X-Forwarded-For": HOST, "X-Real-IP": HOST, "Forwarded": f"for={HOST}"}


@pytest.fixture(autouse=True)
async def internal_url(hass: HomeAssistant) -> None:
    await async_process_ha_core_config(
        hass, {"internal_url": "http://192.168.1.5:8123"}
    )


def fake_request(peer: object, headers: dict[str, str] | None = None) -> Any:
    """A request whose socket is `peer`, with whatever headers and `remote`."""
    transport = MagicMock()
    transport.get_extra_info.side_effect = lambda key: (
        peer if key == "peername" else None
    )
    return SimpleNamespace(
        transport=transport, headers=CIMultiDict(headers or {}), remote=HOST
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("192.168.1.11", "192.168.1.11"),
        ("::ffff:192.168.1.11", "192.168.1.11"),
        ("::ffff:c0a8:010b", "192.168.1.11"),
        ("fe80::1%eth0", "fe80::1"),
        ("2001:db8::5", "2001:db8::5"),
        (" 192.168.1.11 ", "192.168.1.11"),
        ("tv.local", None),
        ("", None),
    ],
)
def test_addresses_are_normalized(text: str, expected: str | None) -> None:
    address = normalize_address(text)
    assert (None if address is None else str(address)) == expected


@pytest.mark.parametrize(
    "peer", [None, "", "/run/hass.sock", (), (None, 0), ("not-an-ip", 80)]
)
def test_no_usable_peer(peer: object) -> None:
    assert peer_address(fake_request(peer)) is None


def test_no_transport() -> None:
    assert peer_address(SimpleNamespace(transport=None)) is None


async def test_peer_must_be_the_tv(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    assert await async_from_tv(hass, fake_request((HOST, 51000)), mock_entry)
    # The same TV over an IPv6 socket that carries IPv4 (dual-stack listener).
    assert await async_from_tv(
        hass, fake_request((f"::ffff:{HOST}", 51000, 0, 0)), mock_entry
    )
    assert not await async_from_tv(
        hass, fake_request(("192.168.1.12", 51000)), mock_entry
    )
    assert not await async_from_tv(hass, fake_request(None), mock_entry)


async def test_forwarded_headers_and_remote_are_ignored(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """A proxy saying it is the TV (headers, rewritten `remote`) is still refused."""
    request = fake_request(("172.30.32.2", 40000), FORWARDED)
    assert request.remote == HOST
    assert not await async_from_tv(hass, request, mock_entry)


async def test_configured_ipv4_mapped_host(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: f"::ffff:{HOST}"})
    entry.add_to_hass(hass)
    assert await async_from_tv(hass, fake_request((HOST, 1)), entry)


async def test_tv_set_up_by_name_is_looked_up(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "tv.lan"})
    entry.add_to_hass(hass)
    infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (HOST, 0))]
    with patch.object(
        hass.loop, "getaddrinfo", AsyncMock(return_value=infos)
    ) as lookup:
        assert await async_from_tv(hass, fake_request((HOST, 1)), entry)
        assert await async_from_tv(hass, fake_request((HOST, 2)), entry)
        assert not await async_from_tv(hass, fake_request(("192.168.1.12", 1)), entry)
    assert lookup.await_count == 1  # remembered for a while
    assert lookup.await_args.args[0] == "tv.lan"


async def test_name_that_does_not_resolve_refuses(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "gone.lan"})
    entry.add_to_hass(hass)
    with patch.object(
        hass.loop, "getaddrinfo", AsyncMock(side_effect=socket.gaierror("no"))
    ):
        assert not await async_from_tv(hass, fake_request((HOST, 1)), entry)


async def test_refusal_is_logged_once_in_a_while(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="custom_components.samstream.tv_peer")
    for _ in range(3):
        await async_from_tv(hass, fake_request(("10.0.0.2", 1)), mock_entry)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert "10.0.0.2" in text
    assert HOST in text
    assert "proxy" in text
    assert "NAT" in text
    # The right TV is not logged.
    await async_from_tv(hass, fake_request((HOST, 1)), mock_entry)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
    # Later it is logged again.
    later = hass.loop.time() + 901
    with patch.object(hass.loop, "time", return_value=later):
        await async_from_tv(hass, fake_request(("10.0.0.2", 1)), mock_entry)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2


async def test_wrong_secret_is_not_logged(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = await hass_client_no_auth()
    assert (await client.get("/api/samstream/tv/nope/settings")).status == 404
    assert "Refused a request" not in caplog.text


# The routes, end to end. The test client connects from 127.0.0.1; the TV is
# 192.168.1.11 unless `client_is_the_tv` says otherwise.


async def play_full_screen(hass: HomeAssistant) -> str:
    with patch(f"{PLAYER}.async_get_stream_source", AsyncMock(return_value=RTSP)):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate", "corner": False},
            blocking=True,
        )
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    return f"/api/samstream/tv/{entry.data[CONF_TV_SECRET]}/stream/{stream_name(RTSP)}"


@pytest.mark.parametrize("headers", [{}, FORWARDED])
async def test_routes_refuse_another_address(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
    headers: dict[str, str],
) -> None:
    stream = await play_full_screen(hass)
    secret = setup_entry.data[CONF_TV_SECRET]
    client = await hass_client_no_auth()
    reports: list[int] = []
    async_dispatcher_connect(hass, signal_playing(setup_entry.entry_id), reports.append)
    async_dispatcher_connect(hass, signal_closed(setup_entry.entry_id), reports.append)
    ffmpeg = AsyncMock()
    with patch(SUBPROCESS, ffmpeg):
        for path in (
            f"/api/samstream/tv/{secret}/settings",
            f"/api/samstream/tv/{secret}/session?since=0&playing=1&closed=1",
            stream,
        ):
            response = await client.get(path, headers=headers)
            # Without a trusted proxy set up, HA itself refuses forwarded headers.
            assert response.status == (400 if headers else 404), path
    ffmpeg.assert_not_called()
    assert reports == []  # nobody else can say the TV closed Samstream


async def test_routes_answer_the_tv(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    stream = await play_full_screen(hass)
    secret = setup_entry.data[CONF_TV_SECRET]
    client_is_the_tv(hass, setup_entry)
    client = await hass_client_no_auth()
    assert (await client.get(f"/api/samstream/tv/{secret}/settings")).status == 200
    session = await client.get(f"/api/samstream/tv/{secret}/session?since=0")
    assert (await session.json())["command"]["stream"]["url"].endswith(stream)
    ffmpeg = FakeFfmpeg(FTYP + box(b"moov", box(b"mp4v")))  # no video: an error
    with patch(SUBPROCESS, ffmpeg):
        async with client.ws_connect(stream) as ws:
            await ws.send_str(json.dumps({"type": "mse"}))
            answer = await ws.receive_json(timeout=5)
    assert answer["type"] == "error"  # served: ffmpeg ran, its output had no video
    assert RTSP in ffmpeg.args


@pytest.fixture
async def behind_a_trusted_proxy(
    hass: HomeAssistant, mock_entry: MockConfigEntry, mock_tv: MagicMock
) -> MockConfigEntry:
    """HA set up to trust a reverse proxy on 127.0.0.1 (it rewrites `remote`)."""
    assert await async_setup_component(
        hass,
        "http",
        {"http": {"use_x_forwarded_for": True, "trusted_proxies": [TEST_CLIENT]}},
    )
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    return mock_entry


async def test_trusted_proxy_cannot_speak_for_the_tv(
    hass: HomeAssistant,
    behind_a_trusted_proxy: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    """HA believes the proxy that the request is the TV's; Samstream does not."""
    stream = await play_full_screen(hass)
    secret = behind_a_trusted_proxy.data[CONF_TV_SECRET]
    client = await hass_client_no_auth()
    ffmpeg = AsyncMock()
    with patch(SUBPROCESS, ffmpeg):
        for path in (
            f"/api/samstream/tv/{secret}/settings",
            f"/api/samstream/tv/{secret}/session?since=0",
            stream,
        ):
            response = await client.get(path, headers={"X-Forwarded-For": HOST})
            assert response.status == 404, path
    ffmpeg.assert_not_called()


# Corner picture addresses.


@pytest.fixture
async def corner(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    no_notifier: dict[str, AsyncMock],
    hass_client_no_auth: ClientSessionGenerator,
) -> SimpleNamespace:
    """A camera in the corner over YouTube; the test client is the TV."""
    mock_tv.foreground_app = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    mock_tv.app_status = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    for call in ("show", "close", "alive"):
        no_notifier[call].return_value = True
    client_is_the_tv(hass, setup_entry)

    async def play(**data: object) -> str:
        with patch(f"{PLAYER}.async_get_stream_source", AsyncMock(return_value=RTSP)):
            await hass.services.async_call(
                DOMAIN,
                "play_stream",
                {"entity_id": TV, "camera": "camera.gate", **data},
                blocking=True,
            )
        return no_notifier["show"].await_args.args[3]["url"].split("8123", 1)[1]

    return SimpleNamespace(
        play=play, client=await hass_client_no_auth(), notifier=no_notifier
    )


async def read_frames(client: Any, path: str, ffmpeg: FakeFfmpeg) -> Any:
    """Open the corner picture and read the first picture; leave it open."""
    response = await client.get(path)
    assert response.status == 200
    assert (await response.content.read(len(FRAMES))) == FRAMES
    assert ffmpeg.args  # ffmpeg was started for it
    return response


async def test_corner_is_not_stored(
    hass: HomeAssistant, corner: SimpleNamespace, hass_storage: dict[str, Any]
) -> None:
    await corner.play()
    await hass.async_block_till_done()
    assert RTSP not in json.dumps(hass_storage.get("samstream.streams", {}))


async def test_corner_refuses_another_address(
    hass: HomeAssistant, corner: SimpleNamespace, setup_entry: MockConfigEntry
) -> None:
    path = await corner.play()
    hass.config_entries.async_update_entry(
        setup_entry, data={**setup_entry.data, CONF_HOST: HOST}
    )
    ffmpeg = AsyncMock()
    with patch(SUBPROCESS, ffmpeg):
        assert (await corner.client.get(path)).status == 404
    ffmpeg.assert_not_called()


async def test_corner_expires_with_its_box(
    hass: HomeAssistant, corner: SimpleNamespace
) -> None:
    path = await corner.play(duration=10)
    ffmpeg = FakeFfmpeg(FRAMES)
    with patch(SUBPROCESS, ffmpeg):
        response = await read_frames(corner.client, path, ffmpeg)
        # Still valid when the box's own time is up: the TV started it later.
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=10))
        await hass.async_block_till_done()
        assert not ffmpeg.killed.is_set()
        async_fire_time_changed(
            hass,
            dt_util.utcnow() + timedelta(seconds=10 + CORNER_PREVIEW_GRACE + 1),
        )
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)  # the stream was stopped
        response.close()
    assert hass.data[_PREVIEWS] == {}
    assert (await corner.client.get(path)).status == 404


async def test_corner_goes_when_it_is_dismissed(
    hass: HomeAssistant, corner: SimpleNamespace
) -> None:
    path = await corner.play()
    ffmpeg = FakeFfmpeg(FRAMES)
    with patch(SUBPROCESS, ffmpeg):
        response = await read_frames(corner.client, path, ffmpeg)
        await hass.services.async_call(
            DOMAIN, "stop_stream", {"entity_id": TV}, blocking=True
        )
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)
        response.close()
    corner.notifier["close"].assert_awaited_once()
    assert (await corner.client.get(path)).status == 404


async def test_corner_goes_when_full_screen_takes_over(
    hass: HomeAssistant, corner: SimpleNamespace
) -> None:
    path = await corner.play()
    await corner.play(corner=False)
    assert (await corner.client.get(path)).status == 404


async def test_a_new_corner_replaces_the_old_address(
    hass: HomeAssistant, corner: SimpleNamespace
) -> None:
    first = await corner.play()
    second = await corner.play()
    assert first != second
    assert (await corner.client.get(first)).status == 404
    assert list(hass.data[_PREVIEWS]) == [second.rsplit("/", 1)[1]]


async def test_corner_not_shown_leaves_no_address(
    hass: HomeAssistant, corner: SimpleNamespace, mock_tv: MagicMock
) -> None:
    corner.notifier["show"].return_value = False
    await corner.play()
    assert hass.data.get(_PREVIEWS) == {}
    mock_tv.launch_app.assert_awaited()  # it went full screen instead


async def test_corner_has_one_reader_and_a_reconnect_replaces_it(
    hass: HomeAssistant, corner: SimpleNamespace
) -> None:
    """The TV reconnects after a drop Home Assistant may not have seen yet."""
    path = await corner.play()
    first, second = FakeFfmpeg(FRAMES), FakeFfmpeg(FRAMES)
    with patch(SUBPROCESS, first):
        old = await read_frames(corner.client, path, first)
    with patch(SUBPROCESS, second):
        new = await read_frames(
            corner.client, f"{path}?note=read 1 pictures, then: timeout", second
        )
    await asyncio.wait_for(first.killed.wait(), 5)  # the old ffmpeg stopped
    assert not second.killed.is_set()  # the new one serves
    token = path.rsplit("/", 1)[1]
    reader = hass.data[_PREVIEWS][token].reader
    assert reader is not None
    assert not reader.done()
    old.close()
    new.close()
    await asyncio.wait_for(second.killed.wait(), 5)


async def test_another_address_cannot_take_the_corner_over(
    hass: HomeAssistant, corner: SimpleNamespace
) -> None:
    path = await corner.play()
    ffmpeg = FakeFfmpeg(FRAMES)
    with patch(SUBPROCESS, ffmpeg):
        response = await read_frames(corner.client, path, ffmpeg)
        with patch(
            "custom_components.samstream.stream_relay.async_from_tv",
            AsyncMock(return_value=False),
        ):
            assert (await corner.client.get(path)).status == 404
        await asyncio.sleep(0.05)
        assert not ffmpeg.killed.is_set()  # the TV keeps its picture
        response.close()
        await asyncio.wait_for(ffmpeg.killed.wait(), 5)


async def test_reconnect_asks_the_camera_for_a_new_source(
    hass: HomeAssistant, corner: SimpleNamespace
) -> None:
    path = await corner.play()
    fresh = "http://gw/live?token=new"
    first, second = FakeFfmpeg(FRAMES), FakeFfmpeg(FRAMES)
    with patch(SUBPROCESS, first):
        old = await read_frames(corner.client, path, first)
        old.close()
        await asyncio.wait_for(first.killed.wait(), 5)
    with (
        patch(SUBPROCESS, second),
        patch(
            "custom_components.samstream.stream_relay.async_get_stream_source",
            AsyncMock(return_value=fresh),
        ),
    ):
        new = await read_frames(corner.client, path, second)
        new.close()
        await asyncio.wait_for(second.killed.wait(), 5)
    assert RTSP in first.args
    assert fresh in second.args


async def test_removing_the_tv_revokes_its_corner(
    hass: HomeAssistant, corner: SimpleNamespace, setup_entry: MockConfigEntry
) -> None:
    await corner.play()
    assert hass.data[_PREVIEWS]
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert hass.data[_PREVIEWS] == {}
