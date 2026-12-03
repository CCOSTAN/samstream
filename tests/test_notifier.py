"""The native notifier client: signing, health, posting, key stamping."""

import hashlib
import hmac
import importlib.util
import io
import re
import zipfile
from pathlib import Path

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.samstream.const import (
    CORNER_FITS,
    CORNER_SIZES,
    CORNERS,
    MAX_CORNER_SECONDS,
    NOTIFICATION_IMAGE_POSITIONS,
    TEXT_POSITIONS,
    TEXT_SIZES,
)
from custom_components.samstream.notifier import (
    CAMERA_FIELDS,
    IMAGE_FIELDS,
    NOTIFIER_KEY_FILE,
    PLAYBACK_STATES,
    Playback,
    async_camera_message,
    async_close_camera,
    async_notifier_alive,
    async_playback,
    async_post_native,
    async_show_camera,
    async_show_image,
    signed_camera_url,
    signed_image_url,
    signed_notify_url,
    stamp_notifier_key,
)

HOST = "192.168.1.11"
SECRET = "the-per-tv-secret"


def test_signed_url_carries_a_verifiable_hmac() -> None:
    """The signature covers ts, nonce, title, content, icon and image."""
    url = signed_notify_url(
        HOST, SECRET, "Doorbell", "Someone is here", icon="alert", now=1000
    )
    q = url.query
    assert url.host == HOST
    assert url.port == 8181
    assert url.path == "/notify"
    assert q["ts"] == "1000"
    assert q["icon"] == "alert"
    message = (
        f"{q['ts']}\n{q['nonce']}\n{q['title']}\n{q['content']}\n"
        f"{q['icon']}\n{q['image']}"
    ).encode()
    expected = hmac.new(SECRET.encode(), message, hashlib.sha256).hexdigest()
    assert q["sig"] == expected


def test_each_url_uses_a_fresh_nonce() -> None:
    """Two posts of the same text get different nonces (no replay by HA)."""
    a = signed_notify_url(HOST, SECRET, "t", "c", now=1000)
    b = signed_notify_url(HOST, SECRET, "t", "c", now=1000)
    assert a.query["nonce"] != b.query["nonce"]


def test_stamp_notifier_key_writes_the_shared_key() -> None:
    """Stamping adds res/shared.key with the secret, keeping other files."""
    src = io.BytesIO()
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("author-signature.xml", "<x/>")
        z.writestr(NOTIFIER_KEY_FILE, "stale")
    stamped = stamp_notifier_key(src.getvalue(), SECRET)
    with zipfile.ZipFile(io.BytesIO(stamped)) as z:
        assert z.read(NOTIFIER_KEY_FILE).decode() == SECRET
        assert z.read("author-signature.xml").decode() == "<x/>"
        # The key appears once, not duplicated.
        assert z.namelist().count(NOTIFIER_KEY_FILE) == 1


async def test_health_check(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"http://{HOST}:8181/health", text="ok")
    assert await async_notifier_alive(hass, HOST) is True


async def test_health_check_down(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"http://{HOST}:8181/health", status=404)
    assert await async_notifier_alive(hass, HOST) is False


async def test_post_native_ok(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"http://{HOST}:8181/notify", text='{"ok":true}')
    assert await async_post_native(hass, HOST, SECRET, "Hi", "There") is True
    sent = aioclient_mock.mock_calls[0][1]
    assert sent.query["title"] == "Hi"
    assert "sig" in sent.query


async def test_post_native_refused(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A 401 (bad/missing signature) is a soft miss, not an error."""
    aioclient_mock.get(f"http://{HOST}:8181/notify", status=401)
    assert await async_post_native(hass, HOST, SECRET, "Hi", "There") is False


async def test_post_native_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """No server at all: still never raises, returns False to fall back."""
    aioclient_mock.get(
        f"http://{HOST}:8181/notify", exc=aiohttp.ClientConnectionError()
    )
    assert await async_post_native(hass, HOST, SECRET, "Hi", "There") is False


VIEW = {
    "corner": "top_right",
    "size": "medium",
    "seconds": "30",
    "url": "http://192.168.1.5:8123/api/samstream/tv/s/mjpeg/n?size=medium&fit=contain",
    "title": "الباب",
    "message": "A parcel & a courier + more",
    "text_position": "bottom",
    "text_size": "normal",
}


def test_camera_url_signs_every_field() -> None:
    """The signature covers each field, in the order the notifier rebuilds them."""
    url = signed_camera_url(HOST, SECRET, VIEW, now=1000)
    q = url.query
    assert url.path == "/camera"
    # The values arrive as sent, also after the URL's own encoding.
    assert {key: q[key] for key in VIEW} == VIEW
    fields = [q["ts"], q["nonce"], "camera", *VIEW.values()]
    expected = hmac.new(
        SECRET.encode(), "\n".join(fields).encode(), hashlib.sha256
    ).hexdigest()
    assert q["sig"] == expected


def test_camera_url_bounds_long_text() -> None:
    url = signed_camera_url(HOST, SECRET, {**VIEW, "message": "x" * 5000})
    assert len(url.query["message"]) == 300


async def test_camera_requests_are_posts(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    for path in ("camera", "camera/message", "camera/close"):
        aioclient_mock.post(f"http://{HOST}:8181/{path}")
    assert await async_show_camera(hass, HOST, SECRET, VIEW)
    assert await async_camera_message(hass, HOST, SECRET, "new")
    assert await async_close_camera(hass, HOST, SECRET)
    assert [call[0] for call in aioclient_mock.mock_calls] == ["POST"] * 3


IMAGE_VIEW = {
    "corner": "center",
    "size": "large",
    "seconds": "20",
    "url": "http://192.168.1.5:8123/local/door.jpg?a=1&b=2",
    "title": "Door",
    "message": "Someone is here",
    "fit": "cover",
    "icon": "doorbell",
    "chime": "on",
}


def test_image_url_signs_every_field() -> None:
    """The still picture request is signed over its own path name and fields."""
    assert set(IMAGE_VIEW) == set(IMAGE_FIELDS)
    url = signed_image_url(HOST, SECRET, IMAGE_VIEW, now=1000)
    q = url.query
    # Under /camera/ so a notifier without it refuses with 404 before checking.
    assert url.path == "/camera/image"
    assert {key: q[key] for key in IMAGE_VIEW} == IMAGE_VIEW
    fields = [q["ts"], q["nonce"], "camera/image", *IMAGE_VIEW.values()]
    expected = hmac.new(
        SECRET.encode(), "\n".join(fields).encode(), hashlib.sha256
    ).hexdigest()
    assert q["sig"] == expected


async def test_image_request_is_a_post_and_a_miss_is_soft(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A notifier without the route answers 404: a plain False, never an error."""
    aioclient_mock.post(f"http://{HOST}:8181/camera/image", status=404)
    assert not await async_show_image(hass, HOST, SECRET, IMAGE_VIEW)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"http://{HOST}:8181/camera/image")
    assert await async_show_image(hass, HOST, SECRET, IMAGE_VIEW)
    assert aioclient_mock.mock_calls[0][0] == "POST"


@pytest.mark.parametrize(
    "answer", [{"status": 401}, {"exc": aiohttp.ClientConnectionError()}]
)
async def test_camera_miss_is_soft(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, answer: dict
) -> None:
    aioclient_mock.post(f"http://{HOST}:8181/camera", **answer)
    assert not await async_show_camera(hass, HOST, SECRET, VIEW)


def test_failed_picture_falls_back_to_the_plain_notification_with_its_icon() -> None:
    """A picture that cannot be fetched posts the usual toast, with its icon."""
    folder = Path(__file__).parent.parent / "tv-app" / "notifier-dotnet"
    program = (folder / "Program.cs").read_text(encoding="utf-8")
    # The fallback keeps the icon NAME and sends no picture address at all, so the
    # plain post copies the bundled icon exactly as for a request with only an icon.
    assert "() => _queue.Enqueue((heading, message, icon, string.Empty))" in program
    assert (
        'string heading = string.IsNullOrEmpty(title) ? "Samstream" : title;' in program
    )
    # The plain post, from there on, is the same code with or without a failed picture.
    assert "string iconPath = imagePath ?? IconCopy(ResolveIcon(icon));" in program


def test_icon_copy_is_new_and_not_a_file_copy() -> None:
    """A File.Copy keeps the old modified time, and the clean-up then deletes it.

    That made every icon toast sent more than five minutes after the install show
    the TV's default bell (the icon was gone before the TV drew it).
    """
    program = (
        Path(__file__).parent.parent / "tv-app" / "notifier-dotnet" / "Program.cs"
    ).read_text(encoding="utf-8")
    body = program[program.index("internal static string IconCopy") :]
    body = body[: body.index("// Download an http(s) image")]
    assert "File.Copy" not in body
    assert "File.WriteAllBytes(copy, File.ReadAllBytes(bundled))" in body


def test_notifier_file_names_differ_after_every_restart() -> None:
    """The TV may keep an icon by its path, so a restart must not reuse old paths."""
    files = (
        Path(__file__).parent.parent / "tv-app" / "notifier-dotnet" / "Files.cs"
    ).read_text(encoding="utf-8")
    assert "DateTimeOffset.UtcNow.ToUnixTimeSeconds()" in files
    assert re.search(r'Prefix \+ Start \+ "-" \+ Interlocked\.Increment', files)


def test_notifier_accepts_what_home_assistant_sends() -> None:
    """The C# side cannot run here: its literals must still match this side's."""
    folder = Path(__file__).parent.parent / "tv-app" / "notifier-dotnet"
    camera = (folder / "CornerCamera.cs").read_text(encoding="utf-8")
    program = (folder / "Program.cs").read_text(encoding="utf-8")

    def keys(table: str) -> tuple[str, ...]:
        body = re.search(rf"> {table} = new .*?\n        \}};", camera, re.DOTALL)
        assert body
        return tuple(re.findall(r'\{ "(\w+)",', body[0]))

    assert keys("Sizes") == CORNER_SIZES
    assert keys("TextSizes") == TEXT_SIZES
    for value in (*CORNERS, *TEXT_POSITIONS):
        assert f'"{value}"' in camera
    for name in CAMERA_FIELDS:
        assert f'q["{name}"]' in program
    assert f"hold > {MAX_CORNER_SECONDS}" in program
    # The still picture route: its fields, its limits and its pictures' fits.
    for name in IMAGE_FIELDS:
        assert f'q["{name}"]' in program
    assert f"stay > {MAX_CORNER_SECONDS}" in program
    assert 'path == "/camera/image"' in program
    toast = (folder / "PictureToast.cs").read_text(encoding="utf-8")
    for position in NOTIFICATION_IMAGE_POSITIONS:
        assert f'"{position}"' in toast
    for fit in CORNER_FITS:
        assert f'"{fit}"' in toast
    assert (
        '"camera/image", corner, size, seconds, url, title, message, fit, icon, chime,'
        in program
    )

    playback = (folder / "Playback.cs").read_text(encoding="utf-8")
    assert 'path == "/playback"' in program
    assert 'q["sig"], "playback")' in program
    for key in ("line", "state", "rate"):
        assert f'\\"{key}\\":' in playback
    for state in PLAYBACK_STATES:
        assert f'"{state}"' in playback


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (
            {"json": {"line": "sdp_dv", "state": "paused", "rate": 24}},
            Playback("sdp_dv", "paused", 24),
        ),
        # Still measuring: the line is marked, the state not yet known.
        (
            {"json": {"line": "sdp_ovde", "state": "", "rate": 0}},
            Playback("sdp_ovde", None, 0),
        ),
        # No known decoder line on this TV.
        ({"json": {"line": "", "state": "", "rate": 0}}, None),
        # A notifier from before this treats the request as a bad notification.
        ({"status": 401, "text": "unauthorized"}, None),
        ({"text": "ok"}, None),
        ({"json": ["playing"]}, None),
        ({"exc": TimeoutError()}, None),
    ],
)
async def test_playback(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    answer: dict,
    expected: Playback | None,
) -> None:
    aioclient_mock.get(f"http://{HOST}:8181/playback", **answer)
    assert await async_playback(hass, HOST, SECRET) == expected
    if expected:
        url = aioclient_mock.mock_calls[0][1]
        signed = "\n".join([url.query["ts"], url.query["nonce"], "playback"])
        assert (
            url.query["sig"]
            == hmac.new(SECRET.encode(), signed.encode(), hashlib.sha256).hexdigest()
        )


def test_package_leaves_out_hidden_files_and_secrets() -> None:
    """Tool state (.swarm, .claude-flow) and keys must never reach the TV."""
    spec = importlib.util.spec_from_file_location(
        "bundle_notifier",
        Path(__file__).parent.parent / "scripts" / "bundle_notifier.py",
    )
    assert spec
    assert spec.loader
    bundler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bundler)
    for name in (
        "res/icons/.swarm/memory.db",
        "res/.claude-flow/neural/patterns.json",
        ".hidden",
        "res/icons/.DS_Store",
        "res/shared.key",
        "author-signature.xml",
        "signature1.xml",
        "bin/Notifier.pdb",
    ):
        assert bundler.LEFT_OUT.search(name), name
    for name in ("res/icons/door.png", "bin/Notifier.dll", "tizen-manifest.xml"):
        assert not bundler.LEFT_OUT.search(name), name


def test_bundled_notifier_carries_no_hidden_files() -> None:
    package = (
        Path(__file__).parent.parent
        / "custom_components"
        / "samstream"
        / "bundled"
        / "notifier.tpk"
    )
    with zipfile.ZipFile(package) as bundle:
        names = bundle.namelist()
    hidden = [n for n in names if any(part.startswith(".") for part in n.split("/"))]
    assert not hidden


def test_no_debug_route_ships() -> None:
    """The file-system probe used on a test TV must never reach a release."""
    root = Path(__file__).parent.parent
    folder = root / "tv-app" / "notifier-dotnet"
    assert not (folder / "Probe.cs").exists()
    assert "/debug" not in (folder / "Program.cs").read_text(encoding="utf-8")
    package = root / "custom_components" / "samstream" / "bundled" / "notifier.tpk"
    with zipfile.ZipFile(package) as bundle:
        library = bundle.read("bin/Notifier.dll")
    for word in ("/debug", "Probe"):
        assert word.encode("utf-16-le") not in library, word
        assert word.encode() not in library, word
