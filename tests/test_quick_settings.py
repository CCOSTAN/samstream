"""The TV's Quick Settings: read only on request (button or action), never polled."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiosamstream import SamstreamAuthError, SamstreamConnectionError, TvSetting
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samstream.const import DOMAIN
from custom_components.samstream.sensor import (
    TV_SETTING_SENSORS,
)

from .conftest import UUID

TV = "media_player.65_neo_qled_8k"

ENERGY_ON = TvSetting("energysavingsolution", "on", "On", ("off", "on"), dimmed=False)
ENERGY_OFF = TvSetting(
    "energysavingsolution", "off", "إيقاف", ("off", "on"), dimmed=False
)
PICTURE = TvSetting(
    "picturemode", "Eco", "اقتصادي", ("Dynamic", "Standard", "Eco"), dimmed=False
)
BRIGHTNESS = TvSetting("picture_setup", None, "35/50", (), dimmed=False)
GAME = TvSetting("gamemode", "Off", "Off", ("Off", "On"), dimmed=True)


def _entity(hass: HomeAssistant, platform: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{UUID}_{key}"
    )
    assert entity_id, key
    return entity_id


def _settings(*items: TvSetting) -> dict[str, TvSetting]:
    return {item.key: item for item in items}


async def _press(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "button",
        "press",
        {ATTR_ENTITY_ID: _entity(hass, "button", "refresh_settings")},
        blocking=True,
    )


async def test_nothing_is_read_until_asked(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.read_settings = AsyncMock(return_value=_settings(ENERGY_ON))
    await setup_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    mock_tv.read_settings.assert_not_called()
    energy = hass.states.get(_entity(hass, "binary_sensor", "energy_saving_menu"))
    assert energy.state == "unknown"
    assert energy.attributes["last_refreshed"] is None
    assert hass.states.get(_entity(hass, "sensor", "tv_settings")).state == "unknown"
    # No local control needed: the SmartThings field's sensor is not created.
    assert not er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{UUID}_energy_saving"
    )


async def test_button_reads_the_menu(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.read_settings = AsyncMock(
        return_value=_settings(ENERGY_ON, PICTURE, BRIGHTNESS, GAME)
    )
    await _press(hass)
    mock_tv.read_settings.assert_awaited_once()

    energy = hass.states.get(_entity(hass, "binary_sensor", "energy_saving_menu"))
    assert energy.state == "on"
    assert energy.attributes["tv_label"] == "On"
    refreshed = energy.attributes["last_refreshed"]
    assert refreshed is not None
    summary = hass.states.get(_entity(hass, "sensor", "tv_settings"))
    assert summary.state != "unknown"
    assert summary.attributes["energysavingsolution"] == "on"
    assert summary.attributes["picturemode"] == "Eco"
    assert summary.attributes["picture_setup"] == "35/50"  # no token: the label
    assert summary.attributes["gamemode"] == "Off"
    assert summary.attributes["dimmed"] == ["gamemode"]
    assert summary.attributes["placeholder"] == []

    # Changed on the TV: nothing moves until the next press.
    mock_tv.read_settings.return_value = _settings(ENERGY_OFF)
    await setup_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    energy_id = _entity(hass, "binary_sensor", "energy_saving_menu")
    assert hass.states.get(energy_id).state == "on"
    await _press(hass)
    assert hass.states.get(energy_id).state == "off"
    assert mock_tv.read_settings.await_count == 2


async def test_unlisted_item_is_unavailable(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.read_settings = AsyncMock(return_value=_settings(PICTURE))
    await _press(hass)
    energy = _entity(hass, "binary_sensor", "energy_saving_menu")
    assert hass.states.get(energy).state == "unavailable"


async def test_action_returns_what_was_read(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.read_settings = AsyncMock(return_value=_settings(ENERGY_OFF, PICTURE))
    response = await hass.services.async_call(
        DOMAIN,
        "refresh_settings",
        {ATTR_ENTITY_ID: TV},
        blocking=True,
        return_response=True,
    )
    answer = response[TV]
    assert isinstance(answer, dict)
    assert answer["refreshed"]
    assert answer["settings"] == {
        "energysavingsolution": {
            "value": "off",
            "label": "إيقاف",
            "choices": ["off", "on"],
            "dimmed": False,
            "placeholder": False,
        },
        "picturemode": {
            "value": "Eco",
            "label": "اقتصادي",
            "choices": ["Dynamic", "Standard", "Eco"],
            "dimmed": False,
            "placeholder": False,
        },
    }
    energy = _entity(hass, "binary_sensor", "energy_saving_menu")
    assert hass.states.get(energy).state == "off"
    # Also callable without asking for the answer.
    await hass.services.async_call(
        DOMAIN, "refresh_settings", {ATTR_ENTITY_ID: TV}, blocking=True
    )
    assert mock_tv.read_settings.await_count == 2


async def test_unreachable_tv_keeps_the_last_values(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.read_settings = AsyncMock(return_value=_settings(ENERGY_ON))
    await _press(hass)
    mock_tv.read_settings.side_effect = SamstreamConnectionError("off")
    with pytest.raises(HomeAssistantError):
        await _press(hass)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "refresh_settings",
            {ATTR_ENTITY_ID: TV},
            blocking=True,
            return_response=True,
        )
    energy = _entity(hass, "binary_sensor", "energy_saving_menu")
    assert hass.states.get(energy).state == "on"


async def test_revoked_pairing_starts_reauth(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.read_settings = AsyncMock(side_effect=SamstreamAuthError("revoked"))
    with pytest.raises(HomeAssistantError):
        await _press(hass)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]


async def test_every_item_has_a_sensor_enabled_but_hidden(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    registry = er.async_get(hass)
    for key in TV_SETTING_SENSORS:
        entity_id = _entity(hass, "sensor", f"tv_setting_{key}")
        entry = registry.async_get(entity_id)
        assert entry.disabled_by is None, key
        assert entry.hidden_by is er.RegistryEntryHider.INTEGRATION, key
        assert entry.entity_category is er.EntityCategory.DIAGNOSTIC


async def test_placeholders_and_dimmed_items_are_exposed(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    standin = TvSetting(
        "picturemode",
        "Standard",
        "Standard",
        ("Standard",),
        dimmed=True,
        placeholder=True,
    )
    mock_tv.read_settings = AsyncMock(return_value=_settings(standin, GAME, BRIGHTNESS))
    await _press(hass)

    picture = hass.states.get(_entity(hass, "sensor", "tv_setting_picturemode"))
    assert picture.state == "Standard"
    assert picture.attributes["placeholder"] is True
    assert picture.attributes["dimmed"] is True
    game = hass.states.get(_entity(hass, "sensor", "tv_setting_gamemode"))
    assert game.state == "Off"
    assert game.attributes["options"] == ["Off", "On"]
    assert game.attributes["dimmed"] is True
    brightness = hass.states.get(_entity(hass, "sensor", "tv_setting_picture_setup"))
    assert brightness.state == "35/50"  # no token: the menu label
    summary = hass.states.get(_entity(hass, "sensor", "tv_settings"))
    assert summary.attributes["placeholder"] == ["picturemode"]
    assert summary.attributes["picturemode"] == "Standard"


async def test_refresh_button_sits_with_the_settings_sensors(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    registry = er.async_get(hass)
    button = registry.async_get(_entity(hass, "button", "refresh_settings"))
    summary = registry.async_get(_entity(hass, "sensor", "tv_settings"))
    assert button.entity_category is er.EntityCategory.DIAGNOSTIC
    assert button.entity_category == summary.entity_category
