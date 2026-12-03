"""Current app, and the developer host (the machine allowed to install apps)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from aiosamstream.ocf import OcfTvState
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    LIGHT_LUX,
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import SamstreamConfigEntry
from .const import ATTR_APP_ID, CONF_OCF, SCREEN_HOME, SCREEN_OTHER
from .coordinator import SamstreamCoordinator
from .entity import SamstreamEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the current app and developer host sensors."""
    coordinator = entry.runtime_data.coordinator
    entities: list[SensorEntity] = [
        CurrentAppSensor(coordinator),
        DeveloperHostSensor(coordinator),
        TvSettingsSensor(coordinator),
        *(TvSettingSensor(coordinator, key) for key in TV_SETTING_SENSORS),
    ]
    if entry.options.get(CONF_OCF):
        entities += [OcfSensor(coordinator, d) for d in OCF_SENSORS]
    async_add_entities(entities)


class CurrentAppSensor(SamstreamEntity, SensorEntity):
    """Name of the app on screen, for automations ("is Netflix playing?").

    With no app in front it reports `home` when the TV listed all its apps (so it
    must be the home screen, live TV or an input) and `other` when only the
    catalog is known (could also be an app the catalog lacks).
    """

    _attr_translation_key = "current_app"
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator: SamstreamCoordinator) -> None:
        """Create the sensor for the coordinator's TV."""
        super().__init__(coordinator, "current_app")

    @property
    def options(self) -> list[str]:
        """Installed app names, the app on screen, and the two translated states.

        The app on screen may not be an installed app (e.g. the Frame's "Smart
        Hub" from local control); HA rejects an ENUM value outside the options.
        """
        names = set(self.coordinator.apps.values())
        if current := self.coordinator.data.app_name:
            names.add(current)
        names -= {SCREEN_HOME, SCREEN_OTHER}
        return [*sorted(names), SCREEN_HOME, SCREEN_OTHER]

    @property
    def native_value(self) -> str | None:
        """App name, `home`, `other`; unknown while the TV is off."""
        data = self.coordinator.data
        if not data.is_on:
            return None
        if data.app_name:
            return data.app_name
        return SCREEN_HOME if self.coordinator.app_source == "tv" else SCREEN_OTHER

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """The Tizen app ID, for `samstream.launch_app` / `close_app`."""
        return {ATTR_APP_ID: self.coordinator.data.app_id}


class DeveloperHostSensor(SamstreamEntity, SensorEntity):
    """IP address set in the TV's Developer Mode screen."""

    _attr_translation_key = "developer_host"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SamstreamCoordinator) -> None:
        """Create the sensor for the coordinator's TV."""
        super().__init__(coordinator, "developer_host")

    @property
    def available(self) -> bool:
        """Only known after the TV has answered once."""
        return super().available and self.coordinator.data.info is not None

    @property
    def native_value(self) -> str | None:
        """Developer host IP, None when Developer Mode is off."""
        info = self.coordinator.data.info
        return info.developer_ip if info and info.developer_mode else None


class TvSettingsSensor(SamstreamEntity, SensorEntity):
    """When the TV's Quick Settings were last read, with every value read.

    One attribute per Quick Settings item, by the TV's own id (e.g.
    `energysavingsolution: on`, `picturemode: Eco`, `sleeptimer: TimerOff`).
    Values are the TV's untranslated ids where it has them, else what its
    menu shows (`picture_setup: 35/50`, the brightness). Read only on
    request (the Refresh TV settings button or the refresh_settings action).
    """

    _attr_translation_key = "tv_settings"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SamstreamCoordinator) -> None:
        """Create the sensor for the coordinator's TV."""
        super().__init__(coordinator, "tv_settings")

    @property
    def native_value(self) -> datetime | None:
        """Last refresh; unknown until the first one."""
        return self.coordinator.settings_refreshed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Each item's value, and which items the TV shows greyed out."""
        settings = self.coordinator.tv_settings
        values: dict[str, Any] = {
            key: setting.value if setting.value is not None else setting.label
            for key, setting in sorted(settings.items())
        }
        values["dimmed"] = sorted(k for k, s in settings.items() if s.dimmed)
        values["placeholder"] = sorted(k for k, s in settings.items() if s.placeholder)
        return values


# Quick Settings items that get a sensor of their own. The
# on/off Energy Saving Solution has its own binary sensor; any item not listed
# here still shows as an attribute of the TV settings sensor.
TV_SETTING_SENSORS = (
    "picturemode",
    "picture_setup",
    "soundmode",
    "soundoutput",
    "aitech",
    "gamemode",
    "subtitle",
    "auracast",
    "sleeptimer",
    "audiolang",
)


class TvSettingSensor(SamstreamEntity, SensorEntity):
    """One item of the TV's Quick Settings, as of the last refresh.

    The value is the TV's untranslated id when it has one (`Eco`, `TimerOff`),
    else what its menu shows (`35/50`). Greyed-out items are included:
    `dimmed` says the TV greys it out, `placeholder` that it showed one stand-in
    option, which may not be the real value. Read on request only. Enabled but
    hidden from the default dashboards: the data is kept, you pick what to show.
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_visible_default = False

    def __init__(self, coordinator: SamstreamCoordinator, setting: str) -> None:
        """Create the sensor for the Quick Settings tile `setting`."""
        super().__init__(coordinator, f"tv_setting_{setting}")

        self._attr_translation_key = f"tv_setting_{setting}"
        self._setting = setting

    @property
    def available(self) -> bool:
        """Until a refresh shows the TV lacks this item."""
        coordinator = self.coordinator
        listed = (
            coordinator.settings_refreshed is None
            or self._setting in coordinator.tv_settings
        )
        return super().available and listed

    @property
    def native_value(self) -> str | None:
        """The item's value at the last refresh."""
        setting = self.coordinator.tv_settings.get(self._setting)
        if setting is None:
            return None
        return setting.value if setting.value is not None else setting.label

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """What the TV shows, its options, and whether it is greyed out."""
        refreshed = self.coordinator.settings_refreshed
        setting = self.coordinator.tv_settings.get(self._setting)
        return {
            "last_refreshed": refreshed.isoformat() if refreshed else None,
            "tv_label": setting.label if setting else None,
            "options": list(setting.choices) if setting else [],
            "dimmed": setting.dimmed if setting else None,
            "placeholder": setting.placeholder if setting else None,
        }


def _channel(ocf: OcfTvState) -> str | None:
    if ocf.content_input == "webapp":
        return None
    return ocf.channel_name or ocf.channel_number


# 1 is what a wall-hung (landscape) Frame reports; 2 for portrait is a guess.
_ORIENTATIONS = {1: "landscape", 2: "portrait"}


@dataclass(frozen=True, kw_only=True)
class OcfSensorDescription(SensorEntityDescription):
    """A sensor fed by what the TV reports over local control."""

    value_fn: Callable[[OcfTvState], StateType]
    attrs_fn: Callable[[OcfTvState], dict[str, Any]] = lambda _: {}


OCF_SENSORS: tuple[OcfSensorDescription, ...] = (
    OcfSensorDescription(
        key="channel",
        translation_key="channel",
        value_fn=_channel,
        attrs_fn=lambda s: {"number": s.channel_number},
    ),
    OcfSensorDescription(
        key="ambient_light",
        translation_key="ambient_light",
        device_class=SensorDeviceClass.ILLUMINANCE,
        native_unit_of_measurement=LIGHT_LUX,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.illuminance,
        attrs_fn=lambda s: {"level": s.brightness_level},
    ),
    OcfSensorDescription(
        key="sound_detected",
        translation_key="sound_detected",
        value_fn=lambda s: s.sound_detected,
        attrs_fn=lambda s: {"sound_types": list(s.sound_types)},
    ),
    OcfSensorDescription(
        key="remote_battery",
        translation_key="remote_battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        # Off by default: the QN800C and the 2024 Frame list the resource but
        # did not answer it when read, so the sensor only showed unavailable.
        entity_registry_enabled_default=False,
        value_fn=lambda s: s.remote_battery,
    ),
    OcfSensorDescription(
        key="screen_orientation",
        translation_key="screen_orientation",
        device_class=SensorDeviceClass.ENUM,
        options=["landscape", "portrait"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: (
            _ORIENTATIONS.get(s.orientation) if s.orientation is not None else None
        ),
        attrs_fn=lambda s: {"raw": s.orientation},
    ),
    OcfSensorDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.wifi_dbm,
        attrs_fn=lambda s: {
            "frequency": s.wifi_frequency,
            "channel": s.wifi_channel,
            "protocol": s.wifi_protocol,
            "disconnects": s.wifi_disconnects,
        },
    ),
)


class OcfSensor(SamstreamEntity, SensorEntity):
    """A value the TV reports over local control; unavailable until it does."""

    entity_description: OcfSensorDescription

    def __init__(
        self, coordinator: SamstreamCoordinator, description: OcfSensorDescription
    ) -> None:
        """Create the sensor for the coordinator's TV."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """While the TV reports over local control (a channel can be empty)."""
        ocf = self.coordinator.data.ocf
        if not super().available or ocf is None:
            return False
        key = self.entity_description.key
        return key == "channel" or self.entity_description.value_fn(ocf) is not None

    @property
    def native_value(self) -> StateType:
        """The reported value."""
        ocf = self.coordinator.data.ocf
        return self.entity_description.value_fn(ocf) if ocf else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Details that come with the value."""
        ocf = self.coordinator.data.ocf
        return self.entity_description.attrs_fn(ocf) if ocf else {}
