"""The TV's own input names (`get.extsources`) as sources, and the wheel."""

from unittest.mock import MagicMock

import pytest
from aiosamstream import SamstreamError, TvSource
from homeassistant.components.media_player import ATTR_INPUT_SOURCE
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant

from custom_components.samstream.const import DOMAIN

TV = "media_player.65_neo_qled_8k"
PC = TvSource("s/source.layer.hdmi@HDMI1", "PC", current=True, powered=True)
LIVE = TvSource("s/source.layer.tv@TV", "TV", current=False, powered=False)


async def _setup(
    hass: HomeAssistant, entry: object, tv: MagicMock, sources: tuple[TvSource, ...]
) -> None:
    tv.read_sources.return_value = sources
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_sources_listed_under_the_names_the_tv_shows(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    await _setup(hass, mock_entry, mock_tv, (LIVE, PC))
    listed = hass.states.get(TV).attributes["source_list"]
    assert "PC" in listed
    assert "HDMI 2" not in listed  # the fixed guess list is gone


async def test_select_a_listed_source_launches_it(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    await _setup(hass, mock_entry, mock_tv, (LIVE, PC))
    await hass.services.async_call(
        "media_player",
        "select_source",
        {ATTR_ENTITY_ID: TV, ATTR_INPUT_SOURCE: "pc"},
        blocking=True,
    )
    mock_tv.launch_source.assert_awaited_once_with("s/source.layer.hdmi@HDMI1")
    mock_tv.send_keys.assert_not_called()


async def test_unreadable_names_keep_the_fixed_list(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    mock_tv.read_sources.side_effect = SamstreamError("no")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert "HDMI 1" in hass.states.get(TV).attributes["source_list"]
    await hass.services.async_call(
        "media_player",
        "select_source",
        {ATTR_ENTITY_ID: TV, ATTR_INPUT_SOURCE: "HDMI1"},
        blocking=True,
    )
    mock_tv.send_keys.assert_awaited_once_with(["KEY_HDMI1"])


@pytest.mark.usefixtures("setup_entry")
async def test_scroll_turns_the_wheel(hass: HomeAssistant, mock_tv: MagicMock) -> None:
    await hass.services.async_call(
        DOMAIN,
        "pointer",
        {ATTR_ENTITY_ID: TV, "scroll": "down", "scroll_steps": 3},
        blocking=True,
    )
    mock_tv.scroll.assert_awaited_once_with("down", 3)
    mock_tv.move_pointer.assert_not_called()
