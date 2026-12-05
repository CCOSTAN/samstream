"""Fixtures for Samstream integration tests (need the `ha` dependency group)."""

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest
from aiosamstream import AppStatus, DeviceInfo
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_MODEL, CONF_NAME
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samstream.const import CONF_TOKEN, DOMAIN

pytest_plugins = ["pytest_homeassistant_custom_component"]

UUID = "00000000-0000-0000-0000-000000000002"
HOST = "192.168.1.11"
MAC = "aa:bb:cc:00:11:22"
TV_INFO = DeviceInfo(
    uuid=UUID,
    name='65" Neo QLED 8K',
    model_name="QA65QN800CUXEG",
    model_code="23_OSCP_8K_T09",
    year=2023,
    os="Tizen",
    firmware=None,
    mac=MAC,
    ip=HOST,
    network_type="wireless",
    power_on=True,
    developer_mode=True,
    developer_ip="192.168.1.5",
    token_auth=True,
    resolution="7680x4320",
)


YOUTUBE = AppStatus("111299001912", "YouTube", True, False, "2.1.527")
NETFLIX = AppStatus("3201907018807", "Netflix", True, False, "80.24.16020")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading custom_components in every test."""


@pytest.fixture(autouse=True)
def no_notifier() -> Generator[dict[str, AsyncMock]]:
    """No notifier answers: a camera opens full screen unless a test says more."""
    calls = {
        "show": "async_show_camera",
        "message": "async_camera_message",
        "close": "async_close_camera",
        "alive": "async_notifier_alive",
        "start": "async_start_notifier",
    }
    mocks = {key: AsyncMock(return_value=False) for key in calls}
    patches = [
        patch(f"custom_components.samstream.media_player.{name}", mocks[key])
        for key, name in calls.items()
    ]
    # The coordinator starts a missing notifier by itself, through the same two.
    patches += [
        patch(f"custom_components.samstream.coordinator.{calls[key]}", mocks[key])
        for key in ("alive", "start")
    ]
    for each in patches:
        each.start()
    yield mocks
    for each in patches:
        each.stop()


@pytest.fixture(autouse=True)
def playback() -> Generator[AsyncMock]:
    """The TV cannot tell playing from paused unless a test says more."""
    with patch(
        "custom_components.samstream.coordinator.async_playback",
        AsyncMock(return_value=None),
    ) as mock:
        yield mock


@pytest.fixture
def mock_tv() -> Generator[MagicMock]:
    """The library client used by the integration (not the config flow)."""
    tv = MagicMock()
    tv.token = "token"
    tv.device_info = AsyncMock(return_value=TV_INFO)
    tv.send_keys = AsyncMock()
    tv.power_on = AsyncMock()
    tv.wake_on_lan = AsyncMock()
    tv.power_off = AsyncMock()
    tv.close = AsyncMock()
    tv.rendering.get_volume = AsyncMock(return_value=38)
    tv.rendering.get_mute = AsyncMock(return_value=False)
    tv.rendering.set_volume = AsyncMock()
    tv.rendering.set_mute = AsyncMock()
    tv.installed_apps = AsyncMock(return_value=[YOUTUBE, NETFLIX])
    tv.foreground_app = AsyncMock(return_value=None)
    tv.launch_app = AsyncMock()
    tv.close_app = AsyncMock()
    tv.app_status = AsyncMock(return_value=None)
    tv.read_sources = AsyncMock(return_value=())
    tv.launch_source = AsyncMock()
    tv.scroll = AsyncMock()
    # No sdb in tests by default: the coordinator falls back to the catalog.
    with (
        patch("custom_components.samstream.SamsungTV", return_value=tv),
        patch(
            "custom_components.samstream.coordinator.async_list_apps",
            AsyncMock(return_value=None),
        ) as list_apps,
    ):
        tv.list_apps = list_apps
        yield tv


@pytest.fixture
def mock_entry(hass: HomeAssistant) -> MockConfigEntry:
    """A paired TV."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=UUID,
        title=TV_INFO.name,
        data={
            CONF_HOST: HOST,
            CONF_TOKEN: "token",
            CONF_MAC: MAC,
            CONF_MODEL: TV_INFO.model_name,
            CONF_NAME: TV_INFO.name,
        },
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant, mock_entry: MockConfigEntry, mock_tv: MagicMock
) -> MockConfigEntry:
    """Set up the integration with the mocked TV."""
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    return mock_entry


TEST_CLIENT = "127.0.0.1"  # where `hass_client_no_auth` connects from


def client_is_the_tv(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Make the test client the TV: TV routes answer only the TV's own address.

    A data-only update: the integration is not reloaded.
    """
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_HOST: TEST_CLIENT}
    )


@pytest.fixture
def entity_registry_enabled_by_default() -> Generator[None]:
    """Create entities that are disabled by default as enabled (HA core's fixture)."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
        return_value=True,
        new_callable=PropertyMock,
    ):
        yield
