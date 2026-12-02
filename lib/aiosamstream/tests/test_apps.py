"""App status, discovery, foreground detection, launch and close."""

import asyncio
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosamstream import (
    KNOWN_APPS,
    AppStatus,
    ListedApp,
    SamstreamConnectionError,
    SamsungTV,
    parse_app_list,
)
from samsungtvws.exceptions import HttpApiError, ResponseError

YOUTUBE = {"id": "111299001912", "name": "YouTube", "running": True, "visible": False}
NETFLIX = {"id": "3201907018807", "name": "Netflix", "running": True, "visible": True}
NOT_FOUND = {"code": 404, "message": "Not found error.", "status": 404}


def tv_with(rest: MagicMock) -> SamsungTV:
    tv = SamsungTV("192.168.1.11", MagicMock())
    tv._rest = MagicMock(return_value=rest)  # type: ignore[method-assign]  # noqa: SLF001
    return tv


def rest_answering(answers: dict[str, Any]) -> MagicMock:
    """REST stub: app id -> payload, or an exception (list = successive answers)."""
    rest = MagicMock()

    async def status(app_id: str) -> Any:
        answer = answers.get(app_id, NOT_FOUND)
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    rest.rest_app_status = AsyncMock(side_effect=status)
    return rest


def test_app_status_model() -> None:
    status = AppStatus.from_api("111299001912", {**YOUTUBE, "version": "2.1.527"})

    assert status == AppStatus("111299001912", "YouTube", True, False, "2.1.527")


async def test_app_status_not_installed() -> None:
    assert await tv_with(rest_answering({})).app_status("nope") is None


async def test_app_status_retries_empty_answer() -> None:
    rest = rest_answering({"111299001912": [ResponseError("empty"), YOUTUBE]})
    with patch("aiosamstream.tv.REST_RETRY_DELAY", 0):
        status = await tv_with(rest).app_status("111299001912")

    assert status is not None
    assert status.name == "YouTube"


async def test_app_status_gives_up_after_two_empty_answers() -> None:
    rest = rest_answering({"x": [ResponseError("empty"), ResponseError("empty")]})
    with (
        patch("aiosamstream.tv.REST_RETRY_DELAY", 0),
        pytest.raises(SamstreamConnectionError),
    ):
        await tv_with(rest).app_status("x")


async def test_app_status_unreachable() -> None:
    rest = rest_answering({"x": HttpApiError("down")})
    with pytest.raises(SamstreamConnectionError):
        await tv_with(rest).app_status("x")


async def test_installed_apps_skips_unknown_and_flaky() -> None:
    rest = rest_answering(
        {
            "111299001912": YOUTUBE,
            "3201907018807": NETFLIX,
            "flaky": HttpApiError("down"),
        }
    )
    apps = await tv_with(rest).installed_apps(
        ["111299001912", "3201907018807", "x", "flaky"]
    )

    assert [app.name for app in apps] == ["YouTube", "Netflix"]


async def test_installed_apps_fails_when_tv_is_gone() -> None:
    rest = rest_answering({"a": HttpApiError("down"), "b": HttpApiError("down")})
    with pytest.raises(SamstreamConnectionError):
        await tv_with(rest).installed_apps(["a", "b"])


async def test_foreground_app() -> None:
    rest = rest_answering({"111299001912": YOUTUBE, "3201907018807": NETFLIX})
    tv = tv_with(rest)

    foreground = await tv.foreground_app(["111299001912", "3201907018807"])
    assert foreground is not None
    assert foreground.name == "Netflix"
    assert await tv.foreground_app(["111299001912"]) is None


async def test_launch_over_rest() -> None:
    rest = MagicMock(rest_app_run=AsyncMock(return_value=True))
    tv = tv_with(rest)
    with patch.object(tv, "_send_commands", AsyncMock()) as remote:
        await tv.launch_app("111299001912")

    rest.rest_app_run.assert_awaited_once_with("111299001912")
    remote.assert_not_awaited()


async def test_launch_falls_back_to_remote_channel() -> None:
    rest = MagicMock(rest_app_run=AsyncMock(return_value=NOT_FOUND))
    tv = tv_with(rest)
    with patch.object(tv, "_send_commands", AsyncMock()) as remote:
        await tv.launch_app("org.example.native")

    assert remote.await_args is not None
    command = remote.await_args.args[0][0]
    assert command.params["data"]["action_type"] == "NATIVE_LAUNCH"
    assert command.params["data"]["appId"] == "org.example.native"


async def test_launch_with_unparsed_rest_reply_uses_remote_channel() -> None:
    rest = MagicMock(rest_app_run=AsyncMock(side_effect=ResponseError("bad reply")))
    tv = tv_with(rest)
    with patch.object(tv, "_send_commands", AsyncMock()) as remote:
        await tv.launch_app("SmStrm0001.Samstream")

    assert remote.await_args is not None
    command = remote.await_args.args[0][0]
    assert command.params["data"]["action_type"] == "NATIVE_LAUNCH"


async def test_launch_with_payload_uses_deep_link() -> None:
    rest = MagicMock(rest_app_run=AsyncMock())
    tv = tv_with(rest)
    with patch.object(tv, "_send_commands", AsyncMock()) as remote:
        await tv.launch_app("SmStrm0001.Samstream", meta_tag='{"url":"ws://x"}')

    assert remote.await_args is not None
    data = remote.await_args.args[0][0].params["data"]
    assert data["action_type"] == "DEEP_LINK"
    assert data["metaTag"] == '{"url":"ws://x"}'
    rest.rest_app_run.assert_not_awaited()


async def test_launch_unreachable() -> None:
    rest = MagicMock(rest_app_run=AsyncMock(side_effect=HttpApiError("down")))
    with pytest.raises(SamstreamConnectionError):
        await tv_with(rest).launch_app("111299001912")


async def test_close_app() -> None:
    rest = MagicMock(rest_app_close=AsyncMock(return_value=True))
    await tv_with(rest).close_app("111299001912")

    rest.rest_app_close.assert_awaited_once_with("111299001912")


async def test_close_app_unreachable() -> None:
    rest = MagicMock(rest_app_close=AsyncMock(side_effect=TimeoutError))
    with pytest.raises(SamstreamConnectionError):
        await tv_with(rest).close_app("111299001912")


def test_catalog_has_samstream() -> None:
    assert KNOWN_APPS["SmStrm0001.Samstream"] == "Samstream"


def test_parse_app_list() -> None:
    text = (Path(__file__).parent / "fixtures/vd_applist_excerpt.txt").read_text(
        encoding="utf-8"
    )
    assert parse_app_list(text) == [
        ListedApp("111299001912", "9Ur5IzDKqV.TizenYouTube", "YouTube", "2.1.527"),
        ListedApp("111477000821", "Ggl33q588H.MBC", "شاهد MBC", "6.68.1"),
    ]


def test_parse_app_list_empty() -> None:
    assert parse_app_list("get app list...\napps count: 0\n") == []


async def test_foreground_app_stops_at_the_first_visible_app() -> None:
    ids = [f"app{n}" for n in range(12)]
    rest = rest_answering({"app1": {**NETFLIX, "id": "app1"}})
    tv = tv_with(rest)

    foreground = await tv.foreground_app(ids)

    assert foreground is not None
    assert foreground.app_id == "app1"
    # The first group of three answers; the other nine are never asked.
    assert rest.rest_app_status.await_count == 3


async def test_foreground_app_asks_the_given_app_first() -> None:
    ids = [f"app{n}" for n in range(12)]
    rest = rest_answering({"app11": {**NETFLIX, "id": "app11"}})
    tv = tv_with(rest)

    foreground = await tv.foreground_app(ids, first=["app11"])

    assert foreground is not None
    assert foreground.app_id == "app11"
    assert rest.rest_app_status.await_count == 1


async def test_slow_tv_is_not_swept_in_full_on_every_poll() -> None:
    ids = [f"app{n}" for n in range(9)]
    rest = rest_answering({"app2": {**YOUTUBE, "id": "app2"}})
    tv = tv_with(rest)
    clock = {"now": 1000.0}
    with (
        patch("aiosamstream.tv.time.monotonic", lambda: clock["now"]),
        patch("aiosamstream.tv.SLOW_SWEEP_SECONDS", -1.0),
    ):
        assert await tv.foreground_app(ids) is None  # full sweep, counts as slow
        assert rest.rest_app_status.await_count == 9
        rest.rest_app_status.reset_mock()

        clock["now"] += 10  # too soon: only the app that was running
        assert await tv.foreground_app(ids) is None
        assert rest.rest_app_status.await_count == 1

        clock["now"] += 40  # long enough: everything again
        assert await tv.foreground_app(ids) is None
        assert rest.rest_app_status.await_count == 1 + 9


def slow_rest(delay: float) -> MagicMock:
    """REST stub whose every answer takes `delay` seconds (nothing on screen)."""
    rest = MagicMock()

    async def status(app_id: str) -> Any:
        await asyncio.sleep(delay)
        return {"id": app_id, "name": app_id, "running": False, "visible": False}

    rest.rest_app_status = AsyncMock(side_effect=status)
    return rest


async def test_foreground_app_gives_up_when_its_budget_runs_out() -> None:
    ids = [f"app{n}" for n in range(60)]
    rest = slow_rest(0.02)
    tv = tv_with(rest)

    started = time.monotonic()
    foreground = await tv.foreground_app(ids, budget=0.1)

    assert foreground is None
    assert time.monotonic() - started < 0.5
    assert 0 < rest.rest_app_status.await_count < 60
    assert tv._swept_at is None  # noqa: SLF001 - an unfinished look is not a sweep
    assert not tv._sweeping  # noqa: SLF001


async def test_foreground_app_budget_without_any_answer_is_an_error() -> None:
    tv = tv_with(slow_rest(1.0))

    with pytest.raises(SamstreamConnectionError):
        await tv.foreground_app(["app1", "app2"], budget=0.05)


async def test_foreground_app_leaves_the_full_sweep_to_the_one_running() -> None:
    ids = [f"app{n}" for n in range(9)]
    rest = slow_rest(0.02)
    tv = tv_with(rest)

    background = asyncio.create_task(tv.foreground_app(ids))
    await asyncio.sleep(0.01)  # the poll's sweep is under way
    assert tv._sweeping  # noqa: SLF001
    asked = rest.rest_app_status.await_count

    assert await tv.foreground_app(ids, budget=1.0) is None
    # Only the first-app probe is added, not a second sweep of all nine.
    assert rest.rest_app_status.await_count - asked < 9
    assert await background is None
    assert not tv._sweeping  # noqa: SLF001
