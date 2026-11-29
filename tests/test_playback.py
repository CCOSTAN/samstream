"""Playing or paused, as the notifier reads it from the video decoder."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosamstream import SAMSTREAM_APP_ID
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.samstream.const import CONF_TV_SECRET, DOMAIN, TV_HOME_APP
from custom_components.samstream.notifier import Playback

from .conftest import YOUTUBE

TV = "media_player.65_neo_qled_8k"

pytestmark = pytest.mark.usefixtures("setup_entry")


def reading(state: str | None) -> Playback:
    return Playback("sdp_ovde", state, 131 if state == "playing" else 0)


async def refresh(hass: HomeAssistant) -> None:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_TV_SECRET: "secret"}
    )
    await hass.async_block_till_done()
    await hass.config_entries.async_entries(DOMAIN)[
        0
    ].runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


async def media(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(
        "media_player", service, {"entity_id": TV}, blocking=True
    )


@pytest.mark.parametrize(
    ("state", "shown"),
    [("playing", "playing"), ("paused", "paused"), ("none", "on"), (None, "on")],
)
async def test_state(
    hass: HomeAssistant, playback: AsyncMock, state: str | None, shown: str
) -> None:
    playback.return_value = reading(state)
    await refresh(hass)
    tv = hass.states.get(TV)
    assert tv.state == shown
    assert tv.attributes["playback_line"] == "sdp_ovde"


async def test_unknown_tv(hass: HomeAssistant, playback: AsyncMock) -> None:
    await refresh(hass)
    tv = hass.states.get(TV)
    assert tv.state == "on"
    assert "playback_line" not in tv.attributes


async def test_not_asked_without_a_secret(
    hass: HomeAssistant, playback: AsyncMock
) -> None:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    data = {k: v for k, v in entry.data.items() if k != CONF_TV_SECRET}
    hass.config_entries.async_update_entry(entry, data=data)
    await hass.async_block_till_done()
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    playback.reset_mock()
    assert await coordinator.async_current_playback() is None
    playback.assert_not_awaited()


@pytest.mark.parametrize(
    ("state", "key", "after"),
    [("playing", "KEY_PAUSE", "paused"), ("paused", "KEY_PLAY", "playing")],
)
async def test_play_pause_follows_the_tv(  # noqa: PLR0913, PLR0917
    hass: HomeAssistant,
    mock_tv: MagicMock,
    playback: AsyncMock,
    state: str,
    key: str,
    after: str,
) -> None:
    playback.return_value = reading(state)
    await refresh(hass)
    await media(hass, "media_play_pause")
    mock_tv.send_keys.assert_awaited_once_with([key])
    assert hass.states.get(TV).state == after


@pytest.mark.parametrize(
    ("state", "keys"), [("playing", ["KEY_PAUSE"]), ("paused", [])]
)
async def test_takeover_leaves_a_paused_app_alone(
    hass: HomeAssistant,
    mock_tv: MagicMock,
    playback: AsyncMock,
    state: str,
    keys: list[str],
) -> None:
    mock_tv.foreground_app = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    mock_tv.app_status = AsyncMock(return_value=replace(YOUTUBE, visible=True))
    playback.return_value = reading(state)
    await refresh(hass)
    entity = hass.data["entity_components"]["media_player"].get_entity(TV)
    interruption = await entity._async_remember_screen(pause=True)  # noqa: SLF001
    assert [call.args[0][0] for call in mock_tv.send_keys.await_args_list] == keys
    assert interruption.resume is (state == "playing")


async def test_play_camera_asks_the_app_in_front_once(
    hass: HomeAssistant, mock_tv: MagicMock, playback: AsyncMock
) -> None:
    await refresh(hass)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    hass.states.async_set("camera.door", "idle")
    await async_process_ha_core_config(
        hass, {"internal_url": "http://192.168.1.5:8123"}
    )
    with (
        patch(
            "custom_components.samstream.media_player.async_get_stream_source",
            AsyncMock(return_value="rtsp://camera/1"),
        ),
        patch.object(
            coordinator, "async_current_app", AsyncMock(return_value=None)
        ) as front,
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.door"},
            blocking=True,
        )
    # Asked for the corner decision (no corner camera here) and for the takeover.
    front.assert_awaited_once()
    mock_tv.launch_app.assert_awaited_with(SAMSTREAM_APP_ID)


async def test_second_press_does_not_wait_for_the_decoder(
    hass: HomeAssistant, mock_tv: MagicMock, playback: AsyncMock
) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    await media(hass, "media_play_pause")
    await media(hass, "media_play_pause")  # the TV still says playing
    keys = [call.args[0][0] for call in mock_tv.send_keys.await_args_list]
    assert keys == ["KEY_PAUSE", "KEY_PLAY"]


async def test_own_camera_is_not_playing(
    hass: HomeAssistant, mock_tv: MagicMock, playback: AsyncMock
) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    entity = hass.data["entity_components"]["media_player"].get_entity(TV)
    entity._interruption = await entity._async_remember_screen(pause=False)  # noqa: SLF001
    entity.async_write_ha_state()
    assert hass.states.get(TV).state == "on"


async def test_samstream_in_front_is_not_playing(
    hass: HomeAssistant, playback: AsyncMock
) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    coordinator.async_set_updated_data(
        replace(coordinator.data, app_id=SAMSTREAM_APP_ID)
    )
    assert hass.states.get(TV).state == "on"


async def tick(hass: HomeAssistant, seconds: float = 1.1) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


def put_in_front(hass: HomeAssistant, app_id: str) -> None:
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    coordinator.async_set_updated_data(replace(coordinator.data, app_id=app_id))


async def test_a_pause_shows_between_polls(
    hass: HomeAssistant, mock_tv: MagicMock, playback: AsyncMock
) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    mock_tv.device_info.reset_mock()
    playback.return_value = reading("paused")
    await tick(hass)
    assert hass.states.get(TV).state == "paused"
    # Only the notifier was asked: the TV poll has not run.
    mock_tv.device_info.assert_not_awaited()


async def test_one_missed_answer_keeps_the_state(
    hass: HomeAssistant, playback: AsyncMock
) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    playback.return_value = None
    await tick(hass)
    assert hass.states.get(TV).state == "playing"


@pytest.mark.parametrize("app_id", [TV_HOME_APP, SAMSTREAM_APP_ID])
async def test_not_asked_where_nothing_plays(
    hass: HomeAssistant, playback: AsyncMock, app_id: str
) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    put_in_front(hass, app_id)
    playback.reset_mock()
    await tick(hass)
    playback.assert_not_awaited()
    assert hass.states.get(TV).state == "on"


async def test_not_asked_between_polls_without_an_answer(
    hass: HomeAssistant, playback: AsyncMock
) -> None:
    await refresh(hass)
    playback.reset_mock()
    await tick(hass)
    playback.assert_not_awaited()


async def test_a_missing_notifier_is_started_with_growing_waits(
    hass: HomeAssistant, no_notifier: dict[str, AsyncMock]
) -> None:
    await refresh(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert no_notifier["start"].await_count == 1
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert no_notifier["start"].await_count == 1  # waiting before the next try
    coordinator._notifier_next_try = 0.0  # noqa: SLF001
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert no_notifier["start"].await_count == 2
    assert coordinator._notifier_wait == timedelta(seconds=120)  # noqa: SLF001
    await coordinator.async_rescan_apps()  # after an install: no waiting
    await hass.async_block_till_done(wait_background_tasks=True)
    assert no_notifier["start"].await_count == 3


async def test_a_running_notifier_is_left_alone(
    hass: HomeAssistant, no_notifier: dict[str, AsyncMock]
) -> None:
    no_notifier["alive"].return_value = True
    await refresh(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    no_notifier["alive"].assert_awaited()
    no_notifier["start"].assert_not_awaited()


async def test_no_start_while_the_tv_tells(
    hass: HomeAssistant,
    playback: AsyncMock,
    no_notifier: dict[str, AsyncMock],
) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    no_notifier["start"].assert_not_awaited()


async def test_home_is_not_playing(hass: HomeAssistant, playback: AsyncMock) -> None:
    playback.return_value = reading("playing")
    await refresh(hass)
    put_in_front(hass, TV_HOME_APP)
    assert hass.states.get(TV).state == "on"
