"""Constants for the Samstream integration."""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any, Final

DOMAIN: Final = "samstream"

CONF_TOKEN: Final = "token"
CONF_TV_SECRET: Final = "tv_secret"
# The TV's DUID (read over sdb once, kept for certificates covering every TV).
CONF_DUID: Final = "duid"
CONF_WOL_TARGET: Final = "wol_target"
CONF_HA_URL: Final = "ha_url"
CONF_EXTRA_APPS: Final = "extra_apps"
# Fixed, ordered list of camera entity ids the TV app can flip between (Left/
# Right) without an automation having played one first.
CONF_CAMERAS: Final = "cameras"
# Play a camera's sound on the TV (full screen only); on unless switched off.
CONF_CAMERA_SOUND: Final = "camera_sound"
CONF_HDMI_NO_SPACE: Final = "hdmi_no_space"
MAX_CONFIGURED_CAMERAS: Final = 9  # the TV app's digit keys 1-9
CONF_LANGUAGE: Final = "language"
CONF_THEME: Final = "theme"
# Install newer bundled TV apps by themselves (when the TV is on and idle).
CONF_AUTO_UPDATE: Final = "auto_update"
# Press Play on the app Samstream interrupted when going back to it.
CONF_RESUME: Final = "resume_playback"
# The Frame: what turning it off does ("art": Art Mode, "off": fully off).
CONF_FRAME_POWER: Final = "frame_power"
# Voice bridge: a per-TV webhook whose text goes through HA Assist.
CONF_VOICE: Final = "voice_bridge"
CONF_VOICE_WEBHOOK: Final = "voice_webhook_id"
CONF_VOICE_SHOW: Final = "voice_show_reply"
EVENT_VOICE: Final = "samstream_voice"
# How long Assist's answer stays on the TV.
VOICE_REPLY_SECONDS: Final = 8
FRAME_POWER_MODES: Final = ("art", "off")
# Local control (local SmartThings over OCF): HA runs the cloud the TV dials.
CONF_OCF: Final = "local_control"
# The access token onboarding wrote to the TV; it identifies the TV (entry data).
CONF_OCF_TOKEN: Final = "ocf_token"
CONF_OCF_PORT: Final = "ocf_port"
CONF_OCF_HOST: Final = "ocf_host"
# The owner credential onboarding derived, kept to control and later release the TV.
CONF_OCF_OWNER_PSK: Final = "ocf_owner_psk"
CONF_OCF_DEVICE_UUID: Final = "ocf_device_uuid"
CONF_OCF_SECURE_PORT: Final = "ocf_secure_port"
# Set when local control was just connected: show "set up" on the TV once.
CONF_OCF_WELCOME: Final = "ocf_welcome"
DEFAULT_OCF_PORT: Final = 5684
ISSUE_OCF_PORT: Final = "ocf_port"
# Per-entry: raised when release_tv could not confirm the TV let go of ownership.
ISSUE_OCF_RELEASE: Final = "ocf_release"
# How long onboarding waits for the TV to dial the cloud after it is pointed at us.
OCF_ONBOARD_TIMEOUT: Final = 90
# OCF state counts as live this long after the TV last answered. A connected TV is
# re-read every 20 s (aiosamstream), and one that re-dials is back within seconds.
OCF_FRESH: Final = timedelta(seconds=60)

# TV app UI: "auto" follows the TV's own language.
LANGUAGES: Final = ("auto", "ar", "en")
THEMES: Final = ("light", "dark")
DEFAULT_LANGUAGE: Final = "auto"
DEFAULT_THEME: Final = "light"
CONF_AUTHOR_P12: Final = "author_p12"
CONF_DISTRIBUTOR_P12: Final = "distributor_p12"

ATTR_APP_ID: Final = "app_id"
ATTR_PATH: Final = "path"

# Current app sensor states when no known app is in front.
SCREEN_HOME: Final = "home"
SCREEN_OTHER: Final = "other"

# Power state only: a TV is polled cheaply over REST, volume over UPnP when on.
SCAN_INTERVAL: Final = timedelta(seconds=10)
# Option: how often (seconds) Home Assistant asks the TV; power changes reported
# over local control (OCF) trigger an immediate check regardless.
CONF_SCAN_INTERVAL: Final = "scan_interval"
MIN_SCAN_SECONDS: Final = 3
MAX_SCAN_SECONDS: Final = 300
# Playing or paused is asked this often on its own (one small request to the
# notifier) while an app or input is in front, so a pause shows within seconds.
PLAYBACK_INTERVAL: Final = timedelta(seconds=1)
# A TV that is on without its notifier (after standby or an app update) gets it
# started; each further try waits twice as long, up to the maximum.
NOTIFIER_RETRY: Final = timedelta(seconds=30)
NOTIFIER_RETRY_MAX: Final = timedelta(minutes=10)
# The TV's Home screen, as local control names it.
TV_HOME_APP: Final = "com.samsung.tv.csfs"
# Samsung TV Plus, the live-TV layer behind Home: where a Frame went when a picture
# card opened over Home.
TV_PLUS_APP: Final = "3202405035480"
# Installed apps rarely change; rescanning ~18 known IDs takes about 0.5 s.
APP_SCAN_INTERVAL: Final = timedelta(minutes=30)
# Samsung certificates last a year; warn (and renew on sign-in) this early.
RENEW_BEFORE: Final = timedelta(days=30)
CERT_CHECK_INTERVAL: Final = timedelta(hours=12)

# First media player source: presses the remote's Home key.
SOURCE_HOME: Final = "Home"
# The corner camera: drawn by the notifier over whatever is playing.
CORNERS: Final = ("top_left", "top_right", "bottom_left", "bottom_right")
CORNER_SIZES: Final = ("small", "medium", "large")
# How the camera fills the corner box (the TV app's Fit / Fill / Stretch).
CORNER_FITS: Final = ("contain", "cover", "fill")
# The pictures `show_notification` can put beside the text: the file names under
# tv-app/notifier-dotnet/res/icons (without `.png`). The first is the default. Keep it
# in step with that folder, services.yaml and the selector texts; a test checks all
# of them. No name may contain `/`, `\`, `.` or `:`, which the notifier refuses.
NOTIFICATION_ICONS: Final = (
    "samstream",
    "rocket",
    "camera",
    "leak",
    "door",
    "window",
    "washer",
    "doorbell",
    "motion",
    "smoke",
    "fire",
    "bell",
    "warning",
    "info",
    "bulb",
    "thermometer",
    "package",
    "kitchen",
    "car",
)
# `show_notification`'s picture: the notification's own small thumbnail, or a box
# of the corner camera's sizes drawn by the notifier, in a corner or the middle.
NOTIFICATION_IMAGE_SIZES: Final = ("thumbnail", *CORNER_SIZES)
NOTIFICATION_IMAGE_POSITIONS: Final = (*CORNERS, "center")
# The former play_stream `tv_corner` field, still accepted from automations.
TV_CORNERS: Final = ("off", "on", *CORNERS)
# Text over a camera, in the corner and full screen.
TEXT_POSITIONS: Final = ("bottom", "middle", "top")
TEXT_SIZES: Final = ("normal", "large", "extra_large")
# Options (Configure -> Cameras).
CONF_CORNER: Final = "corner_view"
CONF_TV_CORNER: Final = "tv_corner"  # which corner
CONF_CORNER_SIZE: Final = "corner_size"
CONF_CORNER_FIT: Final = "corner_fit"
CONF_CORNER_SECONDS: Final = "corner_seconds"
CONF_TEXT_POSITION: Final = "text_position"
CONF_TEXT_SIZE: Final = "text_size"
DEFAULT_TV_CORNER: Final = "top_right"
DEFAULT_CORNER_SIZE: Final = "large"
DEFAULT_CORNER_FIT: Final = "contain"
# A corner camera cannot be closed with the remote, so it always has an end.
DEFAULT_CORNER_SECONDS: Final = 30
MIN_CORNER_SECONDS: Final = 5
MAX_CORNER_SECONDS: Final = 3600
DEFAULT_TEXT_POSITION: Final = "bottom"
DEFAULT_TEXT_SIZE: Final = "large"
# Sources before the apps, and the remote key each one presses. The TV keeps
# its own names for inputs; these keys work whatever the input is called.
SOURCE_INPUTS: Final = "Input list"
SOURCE_KEYS: Final = {
    SOURCE_HOME: "KEY_HOME",
    # The TV's own input picker: works on every model, whatever inputs it has.
    SOURCE_INPUTS: "KEY_SOURCE",
    "Live TV": "KEY_TV",
    "HDMI 1": "KEY_HDMI1",
    "HDMI 2": "KEY_HDMI2",
    "HDMI 3": "KEY_HDMI3",
    "HDMI 4": "KEY_HDMI4",
}


def source_keys(options: Mapping[str, Any]) -> dict[str, str]:
    """`SOURCE_KEYS`, with the HDMI inputs spelled as the user's TV does.

    Most TVs say "HDMI 1"; some (a 2022 Q70BA, for one) say "HDMI1".
    """
    if not options.get(CONF_HDMI_NO_SPACE):
        return dict(SOURCE_KEYS)
    return {name.replace("HDMI ", "HDMI"): key for name, key in SOURCE_KEYS.items()}
