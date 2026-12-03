"""notify.send_message: native TV notification first, on-screen notice fallback."""

import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Self
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml
from aiosamstream.ocf.state import OcfTvState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.samstream.const import (
    CORNER_FITS,
    CORNERS,
    DOMAIN,
    MAX_CORNER_SECONDS,
    NOTIFICATION_ICONS,
    NOTIFICATION_IMAGE_POSITIONS,
    NOTIFICATION_IMAGE_SIZES,
    TV_HOME_APP,
    TV_PLUS_APP,
)
from custom_components.samstream.media_player import (
    HOME_LEAVE_SECONDS,
    HOME_RETURN_MARGIN_SECONDS,
    SamstreamMediaPlayer,
)
from custom_components.samstream.notifier import notification_icon, notification_image
from custom_components.samstream.validation import vol

ROOT = Path(__file__).parent.parent
COMPONENT = ROOT / "custom_components" / "samstream"
ICON_FILES = ROOT / "tv-app" / "notifier-dotnet" / "res" / "icons"

NOTIFY = "notify.65_neo_qled_8k_notifications"
PLAYER = "media_player.65_neo_qled_8k"
YOUTUBE = "9Ur5IzDKqV.TizenYouTube"
PICTURE = "http://192.168.1.5:8123/local/door.jpg"


def screen_shows(hass: HomeAssistant, **changes: object) -> None:
    """Set what the coordinator thinks is on the TV's screen (an app, or nothing)."""
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.coordinator
    coordinator.update_interval = None  # no poll sets the screen back meanwhile
    coordinator.async_set_updated_data(replace(coordinator.data, **changes))


@pytest.mark.usefixtures("setup_entry")
async def test_falls_back_to_the_tv_notice(hass: HomeAssistant) -> None:
    """When the native notifier is unreachable, show the message on the app."""
    assert hass.states.get(NOTIFY) is not None
    with (
        patch(
            "custom_components.samstream.notify.async_post_native",
            AsyncMock(return_value=False),
        ) as native,
        patch.object(SamstreamMediaPlayer, "async_show_message", AsyncMock()) as shown,
    ):
        await hass.services.async_call(
            "notify",
            "send_message",
            {"entity_id": NOTIFY, "title": "Doorbell", "message": "Someone is here"},
            blocking=True,
        )
    assert native.await_args.args[3] == "Doorbell"
    assert native.await_args.args[4] == "Someone is here"
    assert shown.await_args.kwargs["message"] == "Someone is here"
    assert shown.await_args.kwargs["title"] == "Doorbell"
    assert shown.await_args.kwargs["duration"] == 10.0
    assert shown.await_args.kwargs["return_to_previous"] is True


@pytest.mark.usefixtures("setup_entry")
async def test_identical_message_is_not_repeated(hass: HomeAssistant) -> None:
    """A flood of the same message posts once; a different one still gets through."""
    with patch(
        "custom_components.samstream.notify.async_post_native",
        AsyncMock(return_value=True),
    ) as native:
        for _ in range(3):
            await hass.services.async_call(
                "notify",
                "send_message",
                {"entity_id": NOTIFY, "title": "Motion", "message": "Driveway"},
                blocking=True,
            )
        assert native.await_count == 1

        await hass.services.async_call(
            "notify",
            "send_message",
            {"entity_id": NOTIFY, "title": "Motion", "message": "Back gate"},
            blocking=True,
        )
        assert native.await_count == 2


@pytest.mark.usefixtures("setup_entry")
async def test_native_notifier_skips_the_notice(hass: HomeAssistant) -> None:
    """A successful native post must not also take over the screen."""
    with (
        patch(
            "custom_components.samstream.notify.async_post_native",
            AsyncMock(return_value=True),
        ),
        patch.object(SamstreamMediaPlayer, "async_show_message", AsyncMock()) as shown,
    ):
        await hass.services.async_call(
            "notify",
            "send_message",
            {"entity_id": NOTIFY, "title": "Doorbell", "message": "Someone is here"},
            blocking=True,
        )
    shown.assert_not_awaited()


@pytest.mark.usefixtures("setup_entry")
async def test_show_notification_action_is_native_only(hass: HomeAssistant) -> None:
    """The action posts a native notification and never takes over the screen."""
    with (
        patch(
            "custom_components.samstream.media_player.async_post_native",
            AsyncMock(return_value=True),
        ) as native,
        patch.object(SamstreamMediaPlayer, "async_show_message", AsyncMock()) as shown,
    ):
        for data in ({"title": "Laundry", "message": "Done"}, {"message": "Done"}):
            await hass.services.async_call(
                "samstream",
                "show_notification",
                {"entity_id": PLAYER, **data},
                blocking=True,
            )
    first, second = native.await_args_list
    assert first.args[3:] == ("Laundry", "Done")
    assert second.args[3:] == ("Samstream", "Done")
    shown.assert_not_awaited()


@pytest.mark.usefixtures("setup_entry")
async def test_show_notification_action_fails_without_notifier(
    hass: HomeAssistant,
) -> None:
    """An unreachable notifier is an error, not a silent full-screen fallback."""
    with (
        patch(
            "custom_components.samstream.media_player.async_post_native",
            AsyncMock(return_value=False),
        ),
        patch.object(SamstreamMediaPlayer, "async_show_message", AsyncMock()) as shown,
        pytest.raises(HomeAssistantError) as raised,
    ):
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {"entity_id": PLAYER, "message": "Done"},
            blocking=True,
        )
    assert raised.value.translation_key == "notifier_unreachable"
    shown.assert_not_awaited()


@pytest.mark.usefixtures("setup_entry")
async def test_show_notification_passes_icon_and_image(hass: HomeAssistant) -> None:
    """A chosen icon and an image address reach the notifier; absent ones are empty."""
    with patch(
        "custom_components.samstream.media_player.async_post_native",
        AsyncMock(return_value=True),
    ) as native:
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {
                "entity_id": PLAYER,
                "message": "Parcel",
                "icon": "package",
                "image": "http://192.168.1.5:8123/local/door.jpg",
            },
            blocking=True,
        )
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {"entity_id": PLAYER, "message": "Plain"},
            blocking=True,
        )
    first, second = native.await_args_list
    assert first.kwargs == {
        "icon": "package",
        "image": "http://192.168.1.5:8123/local/door.jpg",
    }
    assert second.kwargs == {"icon": "", "image": ""}


@pytest.mark.usefixtures("setup_entry")
@pytest.mark.parametrize(
    "data",
    [
        {"image": "file:///etc/passwd"},
        {"image": "javascript:alert(1)"},
        {"image": "data:image/png;base64,AAAA"},
        {"image": "ftp://192.168.1.5/door.jpg"},
        {"image": "//192.168.1.5/door.jpg"},
        {"image": "http://"},
        {"image": "/local/door.jpg"},
        {"icon": "../secret"},
        {"icon": "not-a-bundled-icon"},
    ],
)
async def test_show_notification_rejects_bad_image_and_icon(
    hass: HomeAssistant, data: dict[str, str]
) -> None:
    """Only http(s) pictures and bundled icon names get as far as the TV."""
    with (
        patch(
            "custom_components.samstream.media_player.async_post_native",
            AsyncMock(return_value=True),
        ) as native,
        pytest.raises(vol.Invalid),
    ):
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {"entity_id": PLAYER, "message": "Hello", **data},
            blocking=True,
        )
    native.assert_not_awaited()


@pytest.mark.parametrize(
    "good",
    [
        "http://192.168.1.5:8123/local/a.jpg",
        "https://example.com/snap.jpg?token=abc&x=1",
        " HTTPS://Example.com/a.png ",
    ],
)
def test_image_address_accepts_http_and_https(good: str) -> None:
    """Home network addresses are the normal case, so they are allowed."""
    assert notification_image(good) == good.strip()


@pytest.mark.parametrize(
    "bad",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://",
        "http:///path",
        "http://[::1/x",
        "http://host/a b.jpg",
        "http://host/a\nb.jpg",
        "https://example.com/" + "a" * 2100,
    ],
)
def test_image_address_rejects_anything_else(bad: str) -> None:
    """Other schemes, no host, spaces, control characters and huge addresses."""
    with pytest.raises(vol.Invalid):
        notification_image(bad)


def test_empty_image_and_icon_mean_not_set() -> None:
    """A template that renders nothing must not fail the whole automation."""
    assert notification_image("") == ""
    assert notification_image(None) == ""
    assert notification_icon("") == ""
    assert notification_icon(None) == ""


def test_icon_list_has_one_source_of_truth() -> None:
    """The names, the picture files, services.yaml and every translation agree."""
    icons = set(NOTIFICATION_ICONS)
    assert len(icons) == len(NOTIFICATION_ICONS)
    # The notifier falls back silently for names with these characters.
    assert not any(set(name) & set("/\\.:") for name in icons)
    services = yaml.safe_load((COMPONENT / "services.yaml").read_text("utf-8"))
    select = services["show_notification"]["fields"]["icon"]["selector"]["select"]
    assert select["options"] == list(NOTIFICATION_ICONS)
    assert select["translation_key"] == "notification_icon"
    for name in ("strings.json", "translations/en.json", "translations/ar.json"):
        texts = json.loads((COMPONENT / name).read_text("utf-8"))
        shown = texts["selector"]["notification_icon"]["options"]
        assert set(shown) == icons, name
        selectors = texts["selector"]
        assert set(selectors["notification_image_size"]["options"]) == set(
            NOTIFICATION_IMAGE_SIZES
        ), name
        assert set(selectors["image_position"]["options"]) == set(
            NOTIFICATION_IMAGE_POSITIONS
        ), name
        fields = texts["services"]["show_notification"]["fields"]
        assert {"icon", "image"} <= set(fields), name


@pytest.mark.skipif(
    not ICON_FILES.is_dir(), reason="the tv-app folder is not part of this checkout"
)
def test_every_icon_name_has_a_picture_and_the_other_way_round() -> None:
    """A name without a file would show the logo; a file without a name is dead."""
    assert {path.stem for path in ICON_FILES.glob("*.png")} == set(NOTIFICATION_ICONS)


@pytest.mark.usefixtures("setup_entry")
async def test_bigger_picture_goes_to_the_picture_box(hass: HomeAssistant) -> None:
    """A larger `image_size` asks the notifier for a box and posts nothing else."""
    with (
        patch(
            "custom_components.samstream.media_player.async_show_image",
            AsyncMock(return_value=True),
        ) as box,
        patch(
            "custom_components.samstream.media_player.async_post_native",
            AsyncMock(return_value=True),
        ) as native,
    ):
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {
                "entity_id": PLAYER,
                "title": "Door",
                "message": "Someone is here",
                "icon": "doorbell",
                "image": "http://192.168.1.5:8123/local/door.jpg",
                "image_size": "large",
                "image_position": "center",
                "image_fit": "cover",
                "chime": False,
                "duration": 12,
            },
            blocking=True,
        )
    view = box.await_args.args[3]
    assert view["corner"] == "center"
    assert view["size"] == "large"
    assert view["fit"] == "cover"
    assert view["seconds"] == "12"
    assert view["chime"] == "off"
    assert view["url"] == "http://192.168.1.5:8123/local/door.jpg"
    assert (view["title"], view["message"], view["icon"]) == (
        "Door",
        "Someone is here",
        "doorbell",
    )
    native.assert_not_awaited()


@pytest.mark.usefixtures("setup_entry")
async def test_picture_box_defaults_come_from_the_camera_options(
    hass: HomeAssistant,
) -> None:
    """Corner, fit and time default to the Cameras settings."""
    with patch(
        "custom_components.samstream.media_player.async_show_image",
        AsyncMock(return_value=True),
    ) as box:
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {
                "entity_id": PLAYER,
                "message": "Hi",
                "image": "https://example.com/a.jpg",
                "image_size": "small",
            },
            blocking=True,
        )
    view = box.await_args.args[3]
    assert view["corner"] in {*CORNERS}
    assert view["fit"] in CORNER_FITS
    assert 1 <= int(view["seconds"]) <= MAX_CORNER_SECONDS
    assert view["chime"] == "on"
    assert view["title"] == ""


GONE_TO = TV_PLUS_APP  # Samsung TV Plus, where the Frame went from Home


async def send_card(hass: HomeAssistant, seconds: float = 9) -> None:
    """Ask for a big picture; the notifier takes it."""
    with patch(
        "custom_components.samstream.media_player.async_show_image",
        AsyncMock(return_value=True),
    ):
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {
                "entity_id": PLAYER,
                "message": "Someone is here",
                "image": PICTURE,
                "image_size": "large",
                "duration": seconds,
            },
            blocking=True,
        )


async def pass_time(hass: HomeAssistant, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


def pressed(mock_tv: MagicMock) -> list[str]:
    return [call.args[0][0] for call in mock_tv.send_keys.await_args_list]


@pytest.mark.usefixtures("setup_entry")
async def test_card_over_home_sends_the_tv_back_home_when_it_left(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """The card moved a Frame from Home to Live TV: press Home after the card."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass, seconds=9)
    screen_shows(hass, app_id=GONE_TO)
    mock_tv.send_keys.reset_mock()

    await pass_time(hass, 9)  # the card is still up
    assert pressed(mock_tv) == []
    await pass_time(hass, 9 + HOME_RETURN_MARGIN_SECONDS + 1)
    assert pressed(mock_tv) == ["KEY_HOME"]
    # Only once.
    await pass_time(hass, 120)
    assert pressed(mock_tv) == ["KEY_HOME"]


@pytest.mark.usefixtures("setup_entry")
async def test_nothing_is_pressed_when_the_card_did_not_move_the_tv(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """On Home and still there: no key; a later change is the viewer's own."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, HOME_LEAVE_SECONDS + 1)  # the wait for a move is over
    screen_shows(hass, app_id=YOUTUBE)
    await pass_time(hass, 300)
    assert pressed(mock_tv) == []


@pytest.mark.usefixtures("setup_entry")
@pytest.mark.parametrize(
    "app_id", [YOUTUBE, None], ids=["in an app", "no app (Live TV or unknown)"]
)
async def test_nothing_is_pressed_when_the_tv_was_not_on_home(
    hass: HomeAssistant, mock_tv: MagicMock, app_id: str | None
) -> None:
    """A card over an app, Live TV or an unknown screen never sends Home."""
    screen_shows(hass, app_id=app_id)
    await send_card(hass)
    screen_shows(hass, app_id=GONE_TO)
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 300)
    assert pressed(mock_tv) == []


@pytest.mark.usefixtures("setup_entry")
async def test_live_tv_is_a_layer_home_is_pressed_for(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """A TV with local control that went to Live TV (an input) is sent back too."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    screen_shows(
        hass,
        app_id=None,
        ocf=OcfTvState(content_input="dtv", input_source="dtv"),
    )
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 9 + HOME_RETURN_MARGIN_SECONDS + 1)
    assert pressed(mock_tv) == ["KEY_HOME"]


@pytest.mark.usefixtures("setup_entry")
@pytest.mark.parametrize(
    "changes",
    [
        {"app_id": YOUTUBE},
        {"app_id": None, "ocf": OcfTvState(content_input="hdmi", input_source="HDMI1")},
    ],
    ids=["an app", "an HDMI input"],
)
async def test_nothing_is_pressed_when_the_tv_went_to_an_app_or_input(
    hass: HomeAssistant, mock_tv: MagicMock, changes: dict
) -> None:
    """Only the layer behind Home is undone: a viewer's own app or input stays."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    screen_shows(hass, **changes)  # within the first seconds, as if the card did it
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 300)
    assert pressed(mock_tv) == []


@pytest.mark.usefixtures("setup_entry")
async def test_nothing_is_pressed_when_the_viewer_went_elsewhere(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """After the card moved the TV, an app chosen by the viewer is left alone."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    screen_shows(hass, app_id=GONE_TO)
    player = hass.data["entity_components"]["media_player"].get_entity(PLAYER)
    player._home_return.left_at -= 60  # noqa: SLF001 - the move is long past
    screen_shows(hass, app_id=YOUTUBE)
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 300)
    assert pressed(mock_tv) == []


@pytest.mark.usefixtures("setup_entry")
async def test_screen_changing_again_at_once_is_the_same_move(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """The TV may report the screen twice while it settles (app, then input)."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    screen_shows(hass, app_id=None)
    screen_shows(hass, app_id=GONE_TO)
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 9 + HOME_RETURN_MARGIN_SECONDS + 1)
    assert pressed(mock_tv) == ["KEY_HOME"]


@pytest.mark.usefixtures("setup_entry")
async def test_nothing_is_pressed_when_the_viewer_is_back_home_already(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    screen_shows(hass, app_id=GONE_TO)
    screen_shows(hass, app_id=TV_HOME_APP)
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 300)
    assert pressed(mock_tv) == []


@pytest.mark.usefixtures("setup_entry")
async def test_a_second_card_keeps_the_way_home(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """Another card while the first one's move stands: Home after the second."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass, seconds=9)
    screen_shows(hass, app_id=GONE_TO)
    await pass_time(hass, 5)
    await send_card(hass, seconds=6)  # the TV is on the content layer by now
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 9 + HOME_RETURN_MARGIN_SECONDS + 1)  # when the first ended
    assert pressed(mock_tv) == []
    await pass_time(hass, 5 + 6 + HOME_LEAVE_SECONDS + HOME_RETURN_MARGIN_SECONDS + 1)
    assert pressed(mock_tv) == ["KEY_HOME"]


@pytest.mark.usefixtures("setup_entry")
async def test_a_card_after_the_viewer_moved_on_drops_the_plan(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    screen_shows(hass, app_id=GONE_TO)
    player = hass.data["entity_components"]["media_player"].get_entity(PLAYER)
    player._home_return.left_at -= 60  # noqa: SLF001
    screen_shows(hass, app_id=YOUTUBE)
    await send_card(hass)  # over an app now
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 300)
    assert pressed(mock_tv) == []


@pytest.mark.usefixtures("setup_entry")
async def test_a_message_cancels_the_way_home(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """A full-screen message takes the TV over: it has its own way back."""
    screen_shows(hass, app_id=TV_HOME_APP)
    await send_card(hass)
    screen_shows(hass, app_id=GONE_TO)
    await hass.services.async_call(
        "samstream",
        "show_message",
        {"entity_id": PLAYER, "message": "Door", "return_to_previous": False},
        blocking=True,
    )
    mock_tv.send_keys.reset_mock()
    await pass_time(hass, 300)
    assert "KEY_HOME" not in pressed(mock_tv)


@pytest.mark.usefixtures("setup_entry")
async def test_the_card_never_presses_anything_for_other_notifications(
    hass: HomeAssistant, mock_tv: MagicMock
) -> None:
    """Plain and thumbnail notifications do not touch the way home."""
    screen_shows(hass, app_id=TV_HOME_APP)
    mock_tv.send_keys.reset_mock()
    with patch(
        "custom_components.samstream.media_player.async_post_native",
        AsyncMock(return_value=True),
    ) as native:
        for data in (
            {"message": "Hi"},
            {"message": "Hi", "image": PICTURE},
            {"message": "Hi", "image": PICTURE, "image_size": "thumbnail"},
        ):
            await hass.services.async_call(
                "samstream",
                "show_notification",
                {"entity_id": PLAYER, **data},
                blocking=True,
            )
        screen_shows(hass, app_id=GONE_TO)
    assert native.await_count == 3
    await pass_time(hass, 300)
    assert pressed(mock_tv) == []


@pytest.mark.usefixtures("setup_entry")
async def test_no_picture_box_falls_back_to_the_notification(
    hass: HomeAssistant,
) -> None:
    """An old or unreachable notifier: the plain notification, with the image."""
    with (
        patch(
            "custom_components.samstream.media_player.async_show_image",
            AsyncMock(return_value=False),
        ),
        patch(
            "custom_components.samstream.media_player.async_post_native",
            AsyncMock(return_value=True),
        ) as native,
    ):
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {
                "entity_id": PLAYER,
                "message": "Hi",
                "image": "https://example.com/a.jpg",
                "icon": "bell",
                "image_size": "medium",
            },
            blocking=True,
        )
    assert native.await_args.kwargs == {
        "icon": "bell",
        "image": "https://example.com/a.jpg",
    }


@pytest.mark.usefixtures("setup_entry")
@pytest.mark.parametrize(
    "extra",
    [
        {"image_size": "large"},  # no image to show
        {"image": "https://example.com/a.jpg"},  # the default: thumbnail
        {"image": "https://example.com/a.jpg", "image_size": "thumbnail"},
    ],
)
async def test_thumbnail_and_no_image_use_the_plain_notification(
    hass: HomeAssistant, extra: dict[str, str]
) -> None:
    with (
        patch(
            "custom_components.samstream.media_player.async_show_image",
            AsyncMock(return_value=True),
        ) as box,
        patch(
            "custom_components.samstream.media_player.async_post_native",
            AsyncMock(return_value=True),
        ) as native,
    ):
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {"entity_id": PLAYER, "message": "Hi", **extra},
            blocking=True,
        )
    box.assert_not_awaited()
    native.assert_awaited_once()


@pytest.mark.usefixtures("setup_entry")
@pytest.mark.parametrize(
    "data",
    [
        {"image_size": "huge"},
        {"image_position": "middle"},
        {"image_fit": "zoom"},
        {"chime": "loud"},
        {"duration": 0},
        {"duration": 100000},
    ],
)
async def test_picture_fields_are_checked(
    hass: HomeAssistant, data: dict[str, object]
) -> None:
    with (
        patch(
            "custom_components.samstream.media_player.async_show_image",
            AsyncMock(return_value=True),
        ) as box,
        pytest.raises(vol.Invalid),
    ):
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {"entity_id": PLAYER, "message": "Hi", **data},
            blocking=True,
        )
    box.assert_not_awaited()


@pytest.mark.usefixtures("setup_entry")
async def test_title_and_message_only_is_the_same_request_as_before(
    hass: HomeAssistant,
) -> None:
    """Existing automations: one GET /notify with the same fields, no picture box."""
    sent: list[tuple[str, object]] = []

    class Response:
        status = 200

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

    class Session:
        def get(self, url: object, **_: object) -> Response:
            sent.append(("GET", url))
            return Response()

        def post(self, url: object, **_: object) -> Response:
            sent.append(("POST", url))
            return Response()

    with patch("custom_components.samstream.notifier.async_get_clientsession") as get:
        get.return_value = Session()
        await hass.services.async_call(
            "samstream",
            "show_notification",
            {"entity_id": PLAYER, "title": "Doorbell", "message": "Someone is here"},
            blocking=True,
        )
    assert [method for method, _ in sent] == ["GET"]
    url = sent[0][1]
    assert url.path == "/notify"
    assert set(url.query) == {
        "title",
        "content",
        "icon",
        "image",
        "ts",
        "nonce",
        "sig",
    }
    assert (url.query["title"], url.query["content"]) == ("Doorbell", "Someone is here")
    assert (url.query["icon"], url.query["image"]) == ("", "")
