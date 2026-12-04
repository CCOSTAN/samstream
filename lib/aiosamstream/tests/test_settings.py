"""Quick Settings over the `com.samsung.tv.mobilebff` channel.

The fixtures are real answers (QN800C with Arabic menus, 2024 Frame in English),
captured 2026-12-03 with the Wi-Fi name replaced and the client list removed.
"""

import asyncio
import json
from collections import deque
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from aiosamstream import SamsungTV, TvSetting
from aiosamstream.exceptions import (
    SamstreamAuthError,
    SamstreamConnectionError,
    SamstreamError,
    SamstreamTimeoutError,
)
from aiosamstream.settings import (
    ENERGY_SAVING,
    PRIVATE_TILES,
    SETTINGS_EVENT,
    TvSource,
    _merge,
    parse_sources,
    parse_tile,
    parse_tiles,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _capture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


QN800C = _capture("settings_qn800c.json")
FRAME = _capture("settings_frame.json")


# --- parsing ---------------------------------------------------------------------


def test_values_do_not_depend_on_the_menu_language() -> None:
    settings = parse_tiles(QN800C["reply"])
    energy = settings[ENERGY_SAVING]
    assert (energy.value, energy.is_on, energy.choices) == ("off", False, ("off", "on"))
    assert energy.label == "إيقاف"  # what the TV shows, in Arabic
    assert settings["sleeptimer"].value == "TimerOff"
    assert settings["soundmode"].choices == ("Standard", "Amplify")
    assert settings["gamemode"].is_on is False
    assert settings["gamemode"].dimmed is True
    assert settings["subtitle"].value == "off"  # from its caption icon
    assert settings["auracast"].value == "Disable"
    assert settings["auracast"].is_on is None  # not an on/off token


def test_updates_replace_the_first_placeholder() -> None:
    # Sent as one dimmed item each (stand-ins: the TV was in Eco): kept, flagged.
    first = parse_tiles(QN800C["reply"])
    assert first["picturemode"].placeholder is True
    assert first["picturemode"].value == "Standard"
    assert first["picture_setup"].placeholder is True
    assert first["soundmode"].placeholder is False
    merged = parse_tiles(QN800C["reply"])
    for update in QN800C["updates"]:
        merged.update(parse_tiles(update))
    assert not merged["picturemode"].placeholder
    picture = merged["picturemode"]
    # The same mode the TV reported over local control at the time: Eco.
    assert picture.value == "Eco"
    assert picture.choices == ("Dynamic", "Standard", "Eco", "Movie", "FilmMaker")
    brightness = merged["picture_setup"]
    assert (brightness.value, brightness.label) == (None, "35/50")


def test_frame_reports_energy_saving_on() -> None:
    settings = parse_tiles(FRAME["reply"])
    assert settings[ENERGY_SAVING].is_on is True
    assert settings[ENERGY_SAVING].label == "On"
    assert settings["aitech"].value == "on"
    assert settings["gamemode"].dimmed is True  # greyed out, but a real value
    # In Art Mode these tiles are one greyed-out item each: kept, flagged.
    assert settings["picture_setup"].placeholder is True
    assert settings["picture_setup"].label == "50/50"
    assert settings["audiolang"].value == "0"
    assert settings["audiolang"].placeholder is True


def test_private_tiles_are_left_out() -> None:
    for capture in (QN800C, FRAME):
        settings = parse_tiles(capture["reply"])
        assert not PRIVATE_TILES & settings.keys()
        assert "Home Wi-Fi" not in repr(settings)


@pytest.mark.parametrize(
    "tile",
    [
        None,
        "x",
        {"id": "other", "elements": [{}]},
        {"id": "s/setting.layer.x", "elements": []},
        {"id": "s/setting.layer.x", "elements": "x"},
        {"id": "s/setting.layer.x", "elements": [{}, "x"]},
        {"id": "s/setting.layer.x", "current_element_index": "2", "elements": [{}]},
        {"id": "s/setting.layer.x", "current_element_index": "-1", "elements": [{}]},
        {"id": "s/setting.layer.x", "current_element_index": "a", "elements": [{}]},
        {"id": "s/setting.layer.", "elements": [{}]},
    ],
)
def test_malformed_tiles_are_skipped(tile: Any) -> None:
    assert parse_tile(tile) is None


def test_bare_tile_has_no_value() -> None:
    setting = parse_tile({"id": "s/setting.layer.x", "elements": [{"id": "x@"}]})
    assert setting == TvSetting("x", None, None, (), dimmed=False)
    assert parse_tiles("not a list") == {}


# --- the channel -----------------------------------------------------------------


class _Msg:
    def __init__(self, msg_type: Any, data: str | None = None) -> None:
        self.type = msg_type
        self.data = data


def _text(frame: dict[str, Any]) -> _Msg:
    return _Msg(aiohttp.WSMsgType.TEXT, json.dumps(frame))


class FakeChannel:
    """The TV's settings channel: connect, ready, then answer `get.settings.data`."""

    def __init__(
        self,
        capture: dict[str, Any] | None,
        *,
        status: str = "100",
        hello: list[dict[str, Any]] | None = None,
        close_after_reply: bool = False,
        later: list[tuple[float, dict[str, Any]]] | None = None,
    ) -> None:
        self._capture = capture
        self._status = status
        self._close = close_after_reply
        # (delay, data) settings messages the TV sends after the quick ones.
        self._later = deque(later or [])
        self.sent: list[dict[str, Any]] = []
        self.closed = False
        self._q: deque[_Msg] = deque(
            _text(frame)
            for frame in (
                hello
                if hello is not None
                else [
                    # Another client's ready comes first on the QN800C.
                    {"event": "ms.channel.ready"},
                    {"event": "ms.channel.connect", "data": {"id": "c1"}},
                    {"event": "ms.channel.ready"},
                ]
            )
        )

    async def receive(self) -> _Msg:
        if self._q:
            return self._q.popleft()
        if self._later:
            delay, data = self._later.popleft()
            await asyncio.sleep(delay)
            return _text({"event": SETTINGS_EVENT, "data": json.dumps(data)})
        await asyncio.sleep(3600)  # quiet, as the TV is between messages
        raise AssertionError  # pragma: no cover

    def _emit(self, data: dict[str, Any]) -> None:
        self._q.append(_text({"event": SETTINGS_EVENT, "data": json.dumps(data)}))

    async def send_json(self, obj: dict[str, Any]) -> None:
        self.sent.append(obj)
        request = json.loads(obj["params"]["data"])
        assert request["id"] == "get.settings.data"
        self._q.append(_text({"event": "ms.channel.clientConnect", "data": {}}))
        self._emit({"id": "notify.update", "seqId": None, "response": {}})
        self._emit({"id": "get.settings.data", "seqId": "someone else", "response": []})
        if self._capture is None:
            return
        self._q.append(_Msg(aiohttp.WSMsgType.BINARY, "x"))
        self._q.append(_Msg(aiohttp.WSMsgType.TEXT, "not json"))
        self._emit(
            {
                "id": "get.settings.data",
                "seqId": request["seqId"],
                "statusCode": self._status,
                "response": self._capture["reply"],
            }
        )
        if self._close:
            self._q.append(_Msg(aiohttp.WSMsgType.CLOSE))
            return
        for update in self._capture["updates"]:
            self._emit(
                {"id": "event.setting.update", "response": {"updateElement": update}}
            )
        self._emit({"id": "event.setting.update", "response": "odd"})

    async def close(self) -> None:
        self.closed = True


def _tv(channel: FakeChannel, **kwargs: Any) -> SamsungTV:
    session = MagicMock()
    session.ws_connect = AsyncMock(return_value=channel)
    return SamsungTV("192.168.1.11", session, token="t", **kwargs)


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aiosamstream.settings.QUIET", 0.05)
    monkeypatch.setattr("aiosamstream.settings.COLLECT_LIMIT", 0.5)
    monkeypatch.setattr("aiosamstream.settings.READY_TIMEOUT", 0.2)
    monkeypatch.setattr("aiosamstream.settings.REPLY_TIMEOUT", 0.2)


async def test_read_merges_the_updates_and_closes() -> None:
    channel = FakeChannel(QN800C)
    settings = await _tv(channel).read_settings()
    assert settings["picturemode"].value == "Eco"  # from the update, not the reply
    assert settings[ENERGY_SAVING].is_on is False
    assert channel.closed
    [sent] = channel.sent
    assert sent["method"] == "ms.channel.emit"
    assert sent["params"]["event"] == SETTINGS_EVENT
    assert sent["params"]["to"] == "host"


async def test_read_keeps_the_reply_when_the_tv_hangs_up() -> None:
    settings = await _tv(FakeChannel(FRAME, close_after_reply=True)).read_settings()
    assert settings[ENERGY_SAVING].is_on is True


async def test_token_sent_on_connecting_is_kept() -> None:
    hello = [
        {"event": "ms.channel.connect", "data": {"token": "renewed"}},
        {"event": "ms.channel.ready"},
    ]
    seen: list[str] = []
    tv = _tv(FakeChannel(FRAME, hello=hello), on_token=seen.append)
    await tv.read_settings()
    assert seen == ["renewed"]
    assert tv.token == "renewed"


async def test_refused_pairing_is_an_auth_error() -> None:
    hello = [{"event": "ms.channel.unauthorized"}]
    with pytest.raises(SamstreamAuthError):
        await _tv(FakeChannel(FRAME, hello=hello)).read_settings()


async def test_never_ready_times_out() -> None:
    with pytest.raises(SamstreamTimeoutError, match="never became ready"):
        await _tv(FakeChannel(FRAME, hello=[])).read_settings()


async def test_connect_without_ready_asks_anyway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A TV that sends `connect` but never `ready` (issue #9) still gets asked."""
    monkeypatch.setattr("aiosamstream.settings._READY_GRACE", 0.05)
    hello = [{"event": "ms.channel.connect", "data": {"id": "c1"}}]
    channel = FakeChannel(FRAME, hello=hello)
    settings = await _tv(channel).read_settings()
    assert settings
    assert channel.sent  # the request went out without waiting for `ready`


async def test_no_answer_times_out() -> None:
    channel = FakeChannel(None)
    with pytest.raises(SamstreamTimeoutError, match="No settings"):
        await _tv(channel).read_settings()
    assert channel.closed


async def test_refused_request_is_an_error() -> None:
    with pytest.raises(SamstreamError, match=r"refused to list its settings \(500\)"):
        await _tv(FakeChannel(FRAME, status="500")).read_settings()


async def test_closed_before_ready_is_a_connection_error() -> None:
    channel = FakeChannel(FRAME, hello=[])
    channel._q.append(_Msg(aiohttp.WSMsgType.CLOSED))  # noqa: SLF001
    with pytest.raises(SamstreamConnectionError, match="closed"):
        await _tv(channel).read_settings()


@pytest.mark.parametrize("error", [aiohttp.ClientError(), OSError(), TimeoutError()])
async def test_tv_that_refuses_the_port(error: Exception) -> None:
    session = MagicMock()
    session.ws_connect = AsyncMock(side_effect=error)
    with pytest.raises(SamstreamConnectionError, match="Cannot open the settings"):
        await SamsungTV("192.168.1.11", session, token="t").read_settings()


async def test_url_names_the_client_and_carries_the_token() -> None:
    channel = FakeChannel(FRAME)
    tv = _tv(channel)
    await tv.read_settings()
    url = tv._session.ws_connect.call_args.args[0]  # type: ignore[attr-defined]  # noqa: SLF001
    assert url.startswith(
        "wss://192.168.1.11:8002/api/v2/channels/com.samsung.tv.mobilebff?name="
    )
    assert url.endswith("&token=t")


def _update(tile: dict[str, Any]) -> dict[str, Any]:
    return {"id": "event.setting.update", "response": {"updateElement": [tile]}}


def _energy(index: str) -> dict[str, Any]:
    return {
        "id": "s/setting.layer.energysavingsolution",
        "current_element_index": index,
        "elements": [
            {"id": "s/setting.layer.energysavingsolution", "icon": "177_x_off"},
            {"id": "s/setting.layer.energysavingsolution", "icon": "176_x_on"},
        ],
    }


async def test_each_update_extends_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aiosamstream.settings.QUIET", 0.3)
    monkeypatch.setattr("aiosamstream.settings.COLLECT_LIMIT", 3.0)
    # Updates 0.15 s apart: together longer than QUIET, each within it. Other
    # messages (notify.update) do not extend the wait.
    later = [(0.15, _update(_energy("1"))), (0.1, {"id": "notify.update"})]
    later += [(0.05, _update(_energy("0"))), (0.15, _update(_energy("1")))]
    channel = FakeChannel(FRAME, later=later)
    settings = await _tv(channel).read_settings()
    assert settings[ENERGY_SAVING].is_on is True
    assert not channel._later  # noqa: SLF001 - every one was read


async def test_a_tv_that_never_goes_quiet_is_cut_off() -> None:
    later = [(0.02, _update(_energy(str(n % 2)))) for n in range(200)]
    channel = FakeChannel(FRAME, later=later)
    start = asyncio.get_running_loop().time()
    await _tv(channel).read_settings()
    assert asyncio.get_running_loop().time() - start < 1.5  # COLLECT_LIMIT 0.5
    assert channel._later  # noqa: SLF001 - stopped before the end


def test_a_placeholder_never_hides_a_real_value() -> None:
    real = TvSetting("picturemode", "Eco", "Eco", ("Eco", "Movie"), False)
    stand_in = TvSetting(
        "picturemode", "Standard", "Standard", ("Standard",), True, True
    )
    into = {"picturemode": real}
    _merge(into, {"picturemode": stand_in})
    assert into["picturemode"] is real
    _merge(into, {"picturemode": TvSetting("picturemode", "Movie", None, (), False)})
    assert into["picturemode"].value == "Movie"
    only = {"picturemode": stand_in}
    _merge(only, {"picturemode": real})
    assert only["picturemode"] is real


# The reply a QN800C sent to `get.extsources` with a PC on HDMI 1 (2026-12-04).
EXT_SOURCES = [
    {
        "sourceId": "s/source.layer.tv@TV",
        "title": "TV",
        "powerState": "0",
        "currentSource": "false",
    },
    {
        "sourceId": "s/source.layer.hdmi@HDMI1",
        "title": "PC",
        "powerState": "1",
        "currentSource": "true",
    },
    {"sourceId": "d/webapp@123", "title": "Not an input"},
    {"sourceId": "s/source.layer.hdmi@HDMI2", "title": ""},
    "garbage",
]


def test_parse_sources_keeps_the_names_the_tv_shows() -> None:
    assert parse_sources(EXT_SOURCES) == (
        TvSource("s/source.layer.tv@TV", "TV", current=False, powered=False),
        TvSource("s/source.layer.hdmi@HDMI1", "PC", current=True, powered=True),
    )
    assert parse_sources(None) == ()
