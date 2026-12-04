"""Poll the TV's power state, volume and the app on screen."""

from __future__ import annotations

import ipaddress
import logging
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from aiosamstream import (
    KNOWN_APPS,
    SAMSTREAM_APP_ID,
    AppStatus,
    DeviceInfo,
    SamstreamConnectionError,
    SamstreamError,
    SamsungTV,
    TvSetting,
    TvSource,
)
from aiosamstream.ocf import CloudDevice, OcfTvState
from homeassistant.const import CONF_HOST
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    APP_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    CONF_TV_SECRET,
    CONF_WOL_TARGET,
    DOMAIN,
    NOTIFIER_RETRY,
    NOTIFIER_RETRY_MAX,
    OCF_FRESH,
    PLAYBACK_INTERVAL,
    SCAN_INTERVAL,
    TV_HOME_APP,
)
from .installer import async_list_apps, async_start_notifier
from .logos import async_app_logos
from .notifier import Playback, async_notifier_alive, async_playback

if TYPE_CHECKING:
    from . import SamstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

# A TV that has not named its inputs is asked again after this long.
SOURCES_RETRY_SECONDS = 300

# How long a camera or message waits to learn which app is on screen.
FOREGROUND_BUDGET_SECONDS = 6.0


@dataclass(frozen=True)
class SamstreamState:
    """What the entities show."""

    is_on: bool
    # 0-100 from UPnP; None while off or when the TV does not answer UPnP.
    volume: int | None = None
    muted: bool | None = None
    # Last device info the TV reported; kept while it is off.
    info: DeviceInfo | None = None
    # App in the foreground; None for home, live TV, HDMI or an unknown app.
    app_id: str | None = None
    app_name: str | None = None
    # What the TV reports over local control (OCF); None when that is off.
    ocf: OcfTvState | None = None
    # What the video decoder shows, from the notifier; None when it cannot tell.
    playback: Playback | None = None


def default_wol_target(host: str) -> str:
    """Return the TV's subnet broadcast address (assumes /24).

    A global broadcast never leaves a Docker bridge network; a directed one is
    routed out to the LAN.
    """
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return "255.255.255.255"
    return str(ipaddress.IPv4Network(f"{address}/24", strict=False).broadcast_address)


class SamstreamCoordinator(DataUpdateCoordinator[SamstreamState]):
    """An unreachable TV is simply off, so updates never fail."""

    config_entry: SamstreamConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: SamstreamConfigEntry, tv: SamsungTV
    ) -> None:
        """Poll `tv` for `entry`."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(
                    CONF_SCAN_INTERVAL, SCAN_INTERVAL.total_seconds()
                )
            ),
        )
        self.tv = tv
        # Installed apps (id -> name the TV reports), refreshed while the TV is on.
        self.apps: dict[str, str] = {}
        self.app_versions: dict[str, str | None] = {}
        self._tizen_ids: dict[str, str] = {}  # Tizen package ID -> app ID (sdb)
        # App ID -> logo URL, from the user's logo folder (see logos.py).
        self.logos: dict[str, str] = {}
        # "tv" (full list over sdb) or "catalog" (known IDs probed over REST).
        self.app_source = "catalog"
        # True while the Samstream app is being installed (one install at a time).
        self.installing = False
        self._apps_scanned_at: float | None = None
        # The TV's connection to HA's local OCF cloud, when local control is on.
        self.ocf_device: CloudDevice | None = None
        self._reading_playback = False
        # Starting a missing notifier: one try at a time, then a growing wait.
        self._starting_notifier = False
        self._notifier_wait = NOTIFIER_RETRY
        self._notifier_next_try = 0.0
        # The TV's Quick Settings, read only on request (refresh_settings).
        self.tv_settings: dict[str, TvSetting] = {}
        # The inputs the TV lists, under the names it shows (read once per power-on).
        self.sources: tuple[TvSource, ...] = ()
        self._sources_tried_at = 0.0
        self._reading_sources = False
        self.settings_refreshed: datetime | None = None

    @property
    def wol_target(self) -> str:
        """Where Wake-on-LAN packets go (options, else the TV's subnet broadcast)."""
        entry = self.config_entry
        return entry.options.get(CONF_WOL_TARGET) or default_wol_target(
            entry.data[CONF_HOST]
        )

    async def _async_update_data(self) -> SamstreamState:
        previous = self.data
        state = await self._async_read_tv()
        self._async_check_notifier(state)
        self._async_check_sources(state, previous)
        return state

    @callback
    def _async_check_sources(
        self, state: SamstreamState, previous: SamstreamState | None
    ) -> None:
        """Read the TV's input names when it comes on, or if none were read yet."""
        if not state.is_on or self._reading_sources:
            return
        now = time.monotonic()
        came_on = previous is None or not previous.is_on
        # A TV that never answers is not asked again for five minutes.
        if came_on or (
            not self.sources and now - self._sources_tried_at > SOURCES_RETRY_SECONDS
        ):
            self._reading_sources = True
            self.config_entry.async_create_background_task(
                self.hass, self.async_refresh_sources(), "samstream sources"
            )

    async def async_refresh_sources(self) -> tuple[TvSource, ...]:
        """Read the TV's input names now; keeps the old list when the TV won't say."""
        self._reading_sources = True
        self._sources_tried_at = time.monotonic()
        try:
            self.sources = await self.tv.read_sources()
        except SamstreamError as err:
            _LOGGER.debug("No input names from %s: %s", self.config_entry.title, err)
        else:
            self.async_update_listeners()
        finally:
            self._reading_sources = False
        return self.sources

    async def _async_read_tv(self) -> SamstreamState:
        previous = self.data
        try:
            info = await self.tv.device_info()
        except SamstreamConnectionError:
            if previous is not None and previous.is_on:
                _LOGGER.info("%s is off or unreachable", self.config_entry.title)
                await self.tv.close()
            return SamstreamState(is_on=False, info=previous.info if previous else None)

        is_on = info.power_on is not False
        if not is_on:
            if previous is not None and previous.is_on:
                await self.tv.close()
            return SamstreamState(is_on=False, info=info)

        volume: int | None = None
        muted: bool | None = None
        try:
            volume = await self.tv.rendering.get_volume()
            muted = await self.tv.rendering.get_mute()
        except SamstreamError as err:
            _LOGGER.debug("No UPnP volume from %s: %s", self.config_entry.title, err)

        await self._async_scan_apps()
        app_id = app_name = None
        try:
            foreground = await self._async_foreground(previous)
        except SamstreamError as err:
            _LOGGER.debug("No app status from %s: %s", self.config_entry.title, err)
        else:
            if foreground is not None:
                app_id = foreground.app_id
                app_name = self.apps.get(foreground.app_id, foreground.name)
        return self._with_ocf(
            SamstreamState(
                is_on=True,
                volume=volume,
                muted=muted,
                info=info,
                app_id=app_id,
                app_name=app_name,
                playback=await self.async_current_playback(),
            )
        )

    async def async_current_playback(self) -> Playback | None:
        """Playing or paused right now (fresh check); None when unknown."""
        # No secret yet means nothing of ours on the TV could answer.
        secret = self.config_entry.data.get(CONF_TV_SECRET)
        if not secret:
            return None
        return await async_playback(
            self.hass, self.config_entry.data[CONF_HOST], str(secret)
        )

    @callback
    def async_watch_playback(self) -> CALLBACK_TYPE:
        """Ask for playing or paused between polls; returns how to stop."""
        return async_track_time_interval(
            self.hass,
            self._async_poll_playback,
            PLAYBACK_INTERVAL,
            cancel_on_shutdown=True,
        )

    def _watches_playback(self) -> bool:
        """Something that can play is in front, on a TV that can tell."""
        data = self.data
        return (
            data is not None
            and data.is_on
            and data.playback is not None
            and data.app_id not in (SAMSTREAM_APP_ID, TV_HOME_APP)
        )

    async def _async_poll_playback(self, _now: object) -> None:
        if self._reading_playback or self.installing or not self._watches_playback():
            return
        self._reading_playback = True
        try:
            playback = await self.async_current_playback()
        finally:
            self._reading_playback = False
        # One missed answer changes nothing: the next poll drops a gone notifier.
        if playback is None or not self._watches_playback():
            return
        last = self.data.playback
        if last and (last.line, last.state) == (playback.line, playback.state):
            return
        # Not `async_set_updated_data`, for the reason in `async_ocf_updated`.
        self.data = replace(self.data, playback=playback)
        self.async_update_listeners()

    @callback
    def _async_check_notifier(self, state: SamstreamState) -> None:
        """Start the notifier on a TV that is on without it.

        Standby and app updates stop it, and nothing on the TV starts it again
        until Samstream opens; playing or paused would stay unknown till then.
        """
        if not state.is_on or state.playback is not None:
            self._async_reset_notifier_retry()
            return
        if (
            self._starting_notifier
            or self.installing
            or time.monotonic() < self._notifier_next_try
            or not self.config_entry.data.get(CONF_TV_SECRET)
        ):
            return
        self._starting_notifier = True
        self.config_entry.async_create_background_task(
            self.hass, self._async_start_missing_notifier(), f"{DOMAIN}_notifier"
        )

    @callback
    def _async_reset_notifier_retry(self) -> None:
        self._notifier_wait = NOTIFIER_RETRY
        self._notifier_next_try = 0.0

    async def _async_start_missing_notifier(self) -> None:
        entry = self.config_entry
        try:
            # A running one that cannot tell (an unknown TV model) is left alone.
            if not await async_notifier_alive(self.hass, entry.data[CONF_HOST]):
                await async_start_notifier(self.hass, entry)
        finally:
            self._notifier_next_try = (
                time.monotonic() + self._notifier_wait.total_seconds()
            )
            self._notifier_wait = min(self._notifier_wait * 2, NOTIFIER_RETRY_MAX)
            self._starting_notifier = False

    def ocf_state(self) -> OcfTvState | None:
        """Return the TV's local-control state if it reported within OCF_FRESH."""
        device = self.ocf_device
        if device is None or device.last_seen is None:
            return None
        if time.monotonic() - device.last_seen > OCF_FRESH.total_seconds():
            return None
        return device.state

    def _with_ocf(self, state: SamstreamState) -> SamstreamState:
        """Prefer what the TV itself reports over local control.

        Its input tells Live TV, HDMI and apps apart, which the per-app REST
        `visible` flag cannot (and it lags for seconds after an app opens).
        """
        ocf = self.ocf_state()
        if ocf is None or not state.is_on:
            return replace(state, ocf=None) if state.ocf else state
        app_id, app_name = state.app_id, state.app_name
        if ocf.content_input == "webapp" and ocf.app_id:
            app_id = self._store_app_id(ocf)
            app_name = self.apps.get(app_id) or ocf.content_title or app_id
        elif ocf.content_input:  # Live TV, an HDMI input, ...: no app in front
            app_id = app_name = None
        return replace(
            state,
            ocf=ocf,
            app_id=app_id,
            app_name=app_name,
            volume=state.volume if state.volume is not None else ocf.volume,
            muted=state.muted if state.muted is not None else ocf.muted,
        )

    def _store_app_id(self, ocf: OcfTvState) -> str:
        """Name the app by the ID polling, `launch_app` and automations use.

        Local control reports the Tizen package ID; fall back to it only when
        neither the app's icon, the sdb app list nor its name gives the other.
        """
        tizen_id = ocf.app_id or ""
        if ocf.store_app_id:
            return ocf.store_app_id
        if tizen_id in self.apps:
            return tizen_id
        if listed := self._tizen_ids.get(tizen_id):
            return listed
        title = ocf.content_title
        return next((i for i, name in self.apps.items() if name == title), tizen_id)

    @callback
    def async_ocf_updated(self, _device: CloudDevice) -> None:
        """Push new local-control state to the entities.

        Not `async_set_updated_data`: that resets the poll timer, and the TV
        reports every few seconds, so the power check would never run.
        """
        reported = self.ocf_state()
        if (
            self.data is not None
            and reported is not None
            and reported.power is not None
            and reported.power != self.data.is_on
        ):
            # On/off is only learned by polling; the TV just told us it changed.
            self.hass.async_create_task(self.async_request_refresh())
        if self.data is None or not self.data.is_on:
            return
        state = self._with_ocf(self.data)
        if state != self.data:
            self.data = state
            self.async_update_listeners()

    async def async_current_app(self) -> str | None:
        """App on screen right now (fresh check); None for home or Live TV.

        Someone is waiting on this (a camera, a message): on a slow TV with many
        apps it gives up after FOREGROUND_BUDGET_SECONDS rather than asking about
        every one, as the poll does.
        """
        status = await self._async_foreground(self.data, FOREGROUND_BUDGET_SECONDS)
        return status.app_id if status is not None else None

    async def _async_foreground(
        self, previous: SamstreamState | None, budget: float | None = None
    ) -> AppStatus | None:
        """App on screen: re-check the last one first (one request while it stays)."""
        last = previous.app_id if previous else None
        if last is not None and last in self.apps:
            status = await self.tv.app_status(last)
            if status is not None and status.visible:
                return status
        # Samstream's own app first: it is what a camera or message just opened,
        # and on a slow TV with many apps looking at the rest takes a minute.
        return await self.tv.foreground_app(
            self.apps, first=(SAMSTREAM_APP_ID,), budget=budget
        )

    async def _async_scan_apps(self) -> None:
        """Find installed apps: on first contact, then every APP_SCAN_INTERVAL.

        The TV cannot list its apps, so every known ID is asked about.
        """
        now = time.monotonic()
        if (
            self._apps_scanned_at is not None
            and now - self._apps_scanned_at < APP_SCAN_INTERVAL.total_seconds()
        ):
            return
        listed = await async_list_apps(self.hass, self.config_entry)
        if listed is not None:
            # Developer Mode: the TV lists every app over sdb, so there is nothing
            # left to probe and no need for a manual "extra app IDs" option.
            apps = {app.app_id: app.name for app in listed}
            versions = {app.app_id: app.version for app in listed}
            self._tizen_ids = {app.tizen_id: app.app_id for app in listed}
            self.app_source = "tv"
            missing: list[str] = []
        else:
            # No sdb app list (Developer Mode off): probe the known catalog.
            apps, versions = {}, {}
            self.app_source = "catalog"
            missing = [*KNOWN_APPS]
        if missing:
            try:
                found = await self.tv.installed_apps(missing)
            except SamstreamError as err:
                _LOGGER.debug("App scan on %s failed: %s", self.config_entry.title, err)
                return
            apps |= {app.app_id: app.name for app in found}
            versions |= {app.app_id: app.version for app in found}
        self.apps = apps
        self.app_versions = versions
        self.logos = await async_app_logos(self.hass, apps)
        self._apps_scanned_at = now

    async def async_refresh_tv_settings(self) -> dict[str, TvSetting]:
        """Read the TV's Quick Settings now and show them; raises SamstreamError.

        On request only (button or action): these settings rarely change, so
        they are never polled.
        """
        self.tv_settings = await self.tv.read_settings()
        self.settings_refreshed = dt_util.utcnow()
        self.async_update_listeners()
        return self.tv_settings

    @property
    def apps_scanned(self) -> bool:
        """True once the installed apps have been read from the TV at least once."""
        return self._apps_scanned_at is not None

    async def async_rescan_apps(self) -> None:
        """Scan apps on the next refresh (e.g. right after installing one)."""
        self._apps_scanned_at = None
        # An install stops the notifier: start it without waiting out a retry.
        self._async_reset_notifier_retry()
        await self.async_refresh()
