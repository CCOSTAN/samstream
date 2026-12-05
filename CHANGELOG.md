# Changelog

Every release's section below is what Home Assistant shows in the update dialog.

## 0.4.6 (2026-12-05)

The stable release of everything tested in the 0.4.5 and 0.4.6 betas. Thank you to everyone who
tried a beta and sent logs.

**Check your network if the TV reaches Home Assistant through a proxy, NAT or a container
network.** The TV app's requests now get an answer only when they come straight from the TV (see
*Stricter checks on TV relay requests* below). On a typical home network with the TV and Home
Assistant on the same LAN, nothing changes.

### 🔒 Stricter checks on TV relay requests

Reported privately by [CCOSTAN](https://github.com/CCOSTAN); see the [security advisory](https://github.com/Mrslimon/samstream/security/advisories/GHSA-r7px-j7hw-gq89).

- **Changed:** the addresses the Samstream TV app uses (its settings, its commands, the
  full-screen camera stream and the corner camera picture) now answer only a connection that
  comes straight from the TV, from the address Samstream has for it. Forwarded headers from a
  proxy are not taken into account. A TV set up by name instead of IP address is looked up.
- **Changed:** the corner camera picture now has a one-off address that is valid only while its
  box is on the TV. It stops when the box's time is up, when `stop_stream` closes it, or when
  another camera or a full-screen camera replaces it. Home Assistant no longer saves a corner
  camera's stream address.
- **Who needs to change something:** the TV must reach Home Assistant directly, with its own IP
  address. If the TV gets to Home Assistant through a reverse proxy, NAT (a guest or NATed VLAN),
  or a container network that hides the source address (Docker Desktop on Windows or macOS,
  rootless Docker or Podman, for example), the camera no longer shows and the log says
  `Refused a request from the Samstream TV app of …`, with the address it came from. To fix it,
  set Home Assistant's **internal URL** (Settings > System > Network) to Home Assistant's own
  address and port, let the TV connect to it without NAT, and if Home Assistant runs in a
  container, give the container host networking. If the address in the log is an IPv6 address,
  set the internal URL to Home Assistant's IPv4 address.

### 📹 Cameras that show

- **Fixed:** `samstream.play_stream` showed a blank corner box for cameras whose stream is an
  HTTP or MPEG-TS address (Eufy, for example). ffmpeg was asked for RTSP over TCP on every source,
  and it refuses that option on anything but RTSP. It is now asked only for `rtsp://` and
  `rtsps://` sources. Thanks to RedFred69 for the report and the fix
  ([#13](https://github.com/Mrslimon/samstream/issues/13)).
- **Fixed:** cameras whose source is a raw H.264 stream (Eufy Mega Security gives `live.h264`)
  have no timestamps. Samstream now opens them with the camera's own stream options, as Home
  Assistant does (`use_wallclock_as_timestamps`), instead of letting ffmpeg guess the frame rate
  ([#13](https://github.com/Mrslimon/samstream/issues/13),
  [#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** some cameras (a Eufy gateway) hand out a short-lived signed stream address. The
  corner picture reconnects by itself, and it kept reopening the first, expired address. Each
  reconnect now asks the camera for a new one
  ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** a black picture from cameras larger than the TV's decoder takes. When Samstream has
  to re-encode, it now fits the picture inside 1920x1080 as ordinary 4:2:0 video (a 2K doorbell at
  2560x1920, for example). A copied picture taller than 2160 pixels or wider than 4096 (a portrait
  doorbell at 1600x2200) is re-encoded too
  ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** on some TVs (a 2019 Q80 for one) the corner camera showed its frame and caption but no
  picture. The TV app's data folder did not exist there, so no picture could be saved. The app now
  creates the folder, and falls back to the cache folder if it can't
  ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** a camera stream that stops by itself while it is on the TV (the camera or its source
  went away) now ends the camera properly. The TV app clears the picture first and tells Home
  Assistant, which returns the TV the same way as at the end of `duration`. Before, the picture
  froze, and the TV could show "Please turn off and on and then try again (10000)" and drop to
  Home ([#19](https://github.com/Mrslimon/samstream/issues/19), to be confirmed on a 2022 Frame).

### 🖥️ Full-screen camera: your choice of picture and controls

- **New:** `samstream.play_stream` takes `fit: contain | cover | fill` for the full-screen
  camera. It applies to that call only, so a square doorbell can fill the screen without changing
  how your other cameras look. Pressing Up on the remote still changes and saves the fit. A corner
  camera keeps using `corner_fit` ([#17](https://github.com/Mrslimon/samstream/issues/17)).
- **New:** `hud: false` shows only the picture, without the LIVE badge, clock or remote hints.
  Any key on the remote brings them back
  ([#18](https://github.com/Mrslimon/samstream/issues/18)).
- **Fixed:** pressing Play camera in the TV app did nothing when no camera was set up. It now says
  where to add one (Configure → Cameras).

### 🔎 Finding out why a camera stays blank

- **New:** `samstream.diagnose_camera` opens a camera the way Samstream does (corner picture, the
  same source again, full screen copied and re-encoded, a plain decode with and without the
  camera's own options) and returns what ffmpeg found in each. It needs no TV. Run it once and
  attach the log ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** `samstream.diagnose_camera` failed with "not a valid option at 'entity_id'" when the Actions page sent an empty target. It now ignores those fields; a misspelt field is still refused ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Changed:** the debug log now says what ffmpeg found in the camera stream and what is sent to
  the TV (codec, size, copied or re-encoded). It also says who ended a stream (the TV or ffmpeg),
  ffmpeg's exit code and last error lines, how much was sent, and how long the first picture
  took. A camera address with `access_token=` or `key=` in it is hidden in the log.
- **Changed:** the TV app reports what it saw to the log as `TV app:` lines (the picture size it
  decoded, frames shown). It also says why it dropped each corner picture connection, as
  `TV app corner picture, last connection`.

### 🔌 Inputs, scrolling and local control

- **New:** inputs are listed under the names the TV itself shows ("PC", "HDMI1", "TV"), read from
  the TV with no local control. Selecting one switches straight to it. If the TV does not answer,
  the old fixed list is used.
- **New:** the `pointer` action can scroll (`scroll` up or down, `scroll_steps`), like a mouse
  wheel.
- **New:** once local control connects, the TV shows a native Samsung notification ("Samstream is
  set up") when the notifier is installed. Otherwise it shows the on-screen message as before.
- **Changed:** "Set up local control" is on by default in setup.
- **Fixed:** local control on 2018 TVs that stop answering on port 5683. Samstream now also uses
  the port the TV answers a multicast search from, and it looks up the secure port and device ID
  again after you type the PIN. It no longer reports a release as done while the TV still has an
  owner ([#16](https://github.com/Mrslimon/samstream/issues/16)).
- **Changed:** some TVs send `connect` on the Quick Settings channel but never `ready` (a 2022
  Q70BA did). Samstream now asks for the input list anyway instead of giving up
  ([#9](https://github.com/Mrslimon/samstream/issues/9)).

### 🔑 Pairing and installs

- **Changed:** for each connection to the TV, the debug log says whether a saved pairing token was
  used and whether the TV handed out a new one. This helps to find out why some TVs ask for
  permission again ([#11](https://github.com/Mrslimon/samstream/issues/11)).
- **New:** when the TV refuses an install because of the certificate, the log says what the
  certificates look like (issuer, validity, key size, number of TVs, never the email or the TV
  IDs). **Download diagnostics** has the same summary under `signing`
  ([#20](https://github.com/Mrslimon/samstream/issues/20)).

### 🎨 Look

- **Changed:** the Samstream TV app is light blue instead of orange.

**After updating, restart Home Assistant.** The TV app is now 0.16.7. Open **Samstream** on the TV
once from Home Assistant, or press **Install Samstream app**, so the TV gets it (with *auto-update*
on it updates itself).

## 0.4.6b2 (2026-12-05, beta)

### 🔒 Stricter checks on TV relay requests

- **Changed:** the addresses the Samstream TV app uses (its settings, its commands, the full-screen camera stream and the corner camera picture) now answer only a connection that comes straight from the TV, from the address Samstream has for it. Forwarded headers from a proxy are not taken into account. A TV set up by name instead of IP address is looked up.
- **Changed:** the corner camera picture now has a one-off address that is valid only while its box is on the TV. It stops when the box's time is up, when `stop_stream` closes it, or when another camera or a full-screen camera replaces it. Home Assistant no longer saves a corner camera's stream address.
- **Who needs to change something:** the TV must reach Home Assistant directly, with its own IP address. If the TV gets to Home Assistant through a reverse proxy, NAT (a guest or NATed VLAN), or a container network that hides the source address (Docker Desktop on Windows or macOS, rootless Docker or Podman, for example), the camera no longer shows and the log says `Refused a request from the Samstream TV app of …`, with the address it came from. To fix it, set Home Assistant's **internal URL** (Settings > System > Network) to Home Assistant's own address and port, let the TV connect to it without NAT, and if Home Assistant runs in a container, give the container host networking. If the address in the log is an IPv6 address, set the internal URL to Home Assistant's IPv4 address.
- No TV app update is needed for this.

## 0.4.6b1 (2026-12-05, beta)

### 🖼️ A corner picture that stayed blank on some TVs

- **Fixed:** on some TVs (a 2019 Q80 for one) the corner camera showed its frame and caption but no picture. The TV app's data folder did not exist there, so no picture could be saved, and the app reconnected every second. The app now creates the folder, and falls back to the cache folder if it can't (TV app 0.16.7). Open **Samstream** on the TV once from Home Assistant, or press **Install Samstream app**, to update the TV (#15).

## 0.4.5b10 (2026-12-05, beta)

### 🔎 Why the corner picture stays blank on some TVs

- **New:** the TV app (0.16.6, and its native notifier) now tells Home Assistant why it dropped each corner picture connection. It adds a short note to its next request, and the log shows it as `TV app corner picture, last connection`. A TV that keeps closing the connection after one picture shows the reason there (#15).
- Open **Samstream** on the TV once from Home Assistant, or press **Install Samstream app**, so the TV gets the new app.

## 0.4.5b9 (2026-12-05, beta)

### 📷 Tall cameras, and a fix for `diagnose_camera`

- **Fixed:** a camera picture taller than 2160 pixels (a portrait doorbell at 1600x2200 is one) was passed to the TV at full size when its stream was labelled level 5.1, and the TV showed black. Anything bigger than 4096x2160 is now re-encoded to fit (#15).
- **Fixed:** `samstream.diagnose_camera` failed with "not a valid option at 'entity_id'" when the Actions page sent an empty target. It now ignores those fields; a misspelt field is still refused (#15).

### 🔑 Install failures: certificate details

- **New:** when the TV refuses an install because of the certificate, the log now says what the certificates look like (issuer, validity, key size, number of TVs, never the email or the TV IDs). **Download diagnostics** has the same summary under `signing` (#20).

## 0.4.5b8 (2026-12-05, beta)

### 🔎 A camera test that needs no TV, and a new source on every reconnect

- **New:** `samstream.diagnose_camera` opens a camera the way Samstream does (corner picture, the same source again, full screen copied and re-encoded, plain decode with and without the camera's own options) and returns what ffmpeg found in each. Run it once and attach the log (#15).
- **Fixed:** some cameras (Eufy gateway) hand out a short-lived signed stream address. Samstream kept the first one, so the corner picture, which reconnects by itself, reopened an expired address over and over. Each reconnect now asks the camera for a new one (#15).

## 0.4.5b7 (2026-12-05, beta)

### 🔎 Why the corner picture of a Eufy doorbell stays blank

- **Changed:** the debug log line for a corner (picture) stream now says who ended it (the TV or ffmpeg), ffmpeg's exit code, how many pictures and kilobytes were sent, and how long the first picture took. The full-screen line gets the same: fragments and kilobytes sent, and ffmpeg's exit code. In the last log the Eufy corner stream was opened again every second or so and the log could not say why.

## 0.4.5b6 (2026-12-05, beta)

### 🔎 Eufy doorbells: open the stream the way Home Assistant does, and say what the TV sees

- **Fixed:** cameras whose source is a raw H.264 stream (Eufy Mega Security gives `live.h264`) have no timestamps. Home Assistant opens them with `use_wallclock_as_timestamps`; Samstream did not, so ffmpeg guessed 25 frames a second. Samstream now reads the camera's own stream options and passes that one on (#13, #15).
- **Changed:** the debug log now describes what ffmpeg found in the camera stream (format, size, frame rate) and what is sent to the TV (codec, size, re-encoded or copied) in a `TV stream from ... opened` line.
- **Changed:** the TV app sends the TV's first stream reports to the log as `TV app:` lines: the picture size it decoded and how many frames it showed. A black screen with `frames 0` means the TV refuses the picture; frames above 0 point at the way it is drawn. The TV app is version 0.16.5, so open it once from Home Assistant to update it.

## 0.4.5b5 (2026-12-05, beta)

### 🖥️ Full-screen camera: your choice of picture and controls

- **New:** `samstream.play_stream` takes `fit: contain | cover | fill` for the full-screen camera. It applies to that call only, so a square doorbell can fill the screen without changing how your other cameras look. Pressing Up on the remote still changes and saves the fit as before. A corner camera keeps using `corner_fit` (#17).
- **New:** `samstream.play_stream` takes `hud: false` to show only the picture, without the LIVE badge, clock or remote hints. Any key on the remote brings them back (#18).
- **Fixed:** a camera stream that stops by itself while it is on the TV (the camera or its source went away) now ends the camera properly. The TV app clears the picture first and tells Home Assistant, which returns the TV the same way as at the end of `duration`. Before, the picture froze and the TV could show "Please turn off and on and then try again (10000)" and drop to Home (#19, to be confirmed on a 2022 Frame).
- **Changed:** the debug log now says whether the camera source or the TV ended a stream and after how many seconds, and records what the TV app saw (`TV app: ...`). The TV app is version 0.16.4, so open it once from Home Assistant to update it.

## 0.4.5b4 (2026-12-04, beta)

### 🖼️ Black picture from 2K cameras

- **Fixed:** a camera whose picture is larger than 1080p (a 2K doorbell at 2560x1920, for example) showed a black screen on some TVs even though Samstream reported a first frame. When Samstream has to re-encode the picture, it now fits it inside 1920x1080 as ordinary 4:2:0 video (#15).
- **Fixed:** opening the Samstream app on the TV and pressing Play camera did nothing when no camera was set up. It now says where to add one (Configure → Cameras). The TV app is version 0.16.3, so open it once from Home Assistant to update it.

## 0.4.5b3 (2026-12-04, beta)

### 🪵 Debug logs that say why

- **Fixed:** local control (OCF) on 2018 TVs that stop answering on port 5683. Samstream now also talks to the port the TV answers a multicast search from, looks up the secure port and device ID again after you type the PIN, and no longer reports a release as done while the TV still has an owner (#16).
- **Changed:** if the TV's Quick Settings channel sends `connect` but never `ready` (a 2022 Q70BA did), Samstream asks for the input list anyway instead of giving up. The debug log now names every event the TV sent (#9).
- **Changed:** the debug log now includes ffmpeg's last error lines when a camera picture or stream stops, with any token in the address hidden. A camera address with `access_token=` or `key=` is no longer written to the log (#15).
- **Changed:** the debug log says, for each connection to the TV, whether Samstream used a saved pairing token and whether the TV handed out a new one. It helps to find out why some TVs ask for permission again (#11).

## 0.4.5b2 (2026-12-04, beta)

### 🎥 Camera streams that are not RTSP

- **Fixed:** `samstream.play_stream` showed a blank corner box for cameras whose stream is an HTTP or MPEG-TS address (Eufy, for example). Samstream asked ffmpeg for RTSP over TCP on every source, and ffmpeg refuses that option on anything but RTSP. It is now only asked for `rtsp://` and `rtsps://` sources. Thanks to RedFred69 for the report and the fix (#13).

## 0.4.5b1 (2026-12-04, beta)

### 🔌 Input names and scrolling

- **New:** inputs are listed under the names the TV itself shows ("PC", "HDMI1", "TV"), read from the TV with no local control. Selecting one switches straight to it. If the TV does not answer, the old fixed list is used.
- **New:** the `pointer` action can scroll (`scroll` up or down, `scroll_steps`), like a mouse wheel.
- **New:** after local control connects, the TV shows a native Samsung notification ("Samstream is set up") when the notifier is installed, else the on-screen message as before.
- **Changed:** "Set up local control" is on by default in setup.
- **Changed:** the Samstream TV app (0.16.2) is light blue instead of orange.

## 0.4.4 (2026-12-03)

### ⚙️ TV settings on request

- **New:** a **Refresh TV settings** button (in the device's Diagnostic section, beside the settings sensors) and a `samstream.refresh_settings` action read the
  TV's Quick Settings once, over the same connection the SmartThings app uses, and return them.
  Nothing is polled.
- **New:** **Energy saving (TV menu)** shows the TV's *Energy Saving Solution* setting as of the
  last refresh, with a `last_refreshed` attribute. A diagnostic **TV settings** sensor holds
  the rest (sound mode, sound output, AI mode, game mode, sleep timer, subtitles, brightness,
  and picture mode when the TV sends it).
- **Changed:** the older energy-saving sensor is now named **Energy saving mode (SmartThings)**.
  It is a SmartThings field and does not follow the menu setting. While the TV is off it now
  shows what the TV last reported instead of going unavailable.
- **New:** every Quick Settings item now has its own diagnostic sensor (picture mode,
  brightness, sound mode, sound output, AI mode, game mode, subtitles, Auracast, sleep timer,
  audio language), enabled but hidden from default dashboards. Items the TV greys out are included, with `dimmed` and
  `placeholder` attributes: a placeholder is a single greyed-out option, which may be a
  stand-in rather than the real value. A stand-in never replaces a real value.
- **Changed:** **Remote battery** is disabled by default. The tested TVs list it but never
  answer it, even with the TV on.
- **Changed:** **Wi-Fi signal** and **Developer host** are enabled by default for new installs.

### 🔔 Pictures in notifications

- **New:** `samstream.show_notification` takes an optional `icon` and `image`
  ([#10](https://github.com/Mrslimon/samstream/issues/10)).
  - `icon` chooses a bundled picture: `samstream` (the default), `rocket`, `camera`, `leak`,
    `door`, `window`, `washer`, `doorbell`, `motion`, `smoke`, `fire`, `bell`, `warning`, `info`,
    `bulb`, `thermometer`, `package`, `kitchen` or `car`. Most are full colour.
  - `image` is an `http://` or `https://` address the TV downloads and shows instead, such as a
    camera snapshot. If the TV cannot fetch it, the icon is shown. Other kinds of address are
    refused.
- **New:** `image_size` (`thumbnail`, `small`, `medium` or `large`), `image_position` (the four
  corners or `center`), `image_fit` (`contain`, `cover` or `fill`), `chime` and `duration` show
  the picture big, in a card that looks like Samsung's own toast, instead of the notification's
  small thumbnail. The card plays the TV's own notification sound (`chime: false` turns it
  off). If the TV cannot fetch the picture, or its app is too old, you get the ordinary
  notification with the icon. Over the Home screen the card made a Frame leave Home for Live TV, so
  when the TV was on Home and left it for Samsung TV Plus or Live TV, Samstream presses Home
  again a few seconds after the card (never if the TV was elsewhere, went to an app or input, or
  you moved on yourself).
- **Changed:** the notifier on the TV stops a picture download after 8 MB or 8 seconds, no
  longer freezes the screen while it waits, gives every picture and icon file a new name, and
  cleans up after itself: its files in the TV's data folder are wiped at start and trimmed after
  every notification (at most 12 files, 32 MB, 5 minutes).
- The new pictures live in the notifier on the TV. After updating, press **Install Samstream
  app** once so the TV gets them; until then the icon names are accepted but show the logo.
- The pictures are from [Fluent UI Emoji](https://github.com/microsoft/fluentui-emoji) and
  [Tabler Icons](https://github.com/tabler/tabler-icons), both MIT. The old `info` picture was
  the Samstream logo and is now an information sign.

## 0.4.3 (2026-12-02)

0.4.0 to 0.4.3 all came out today, so this lists what changed since the 0.4.0 betas. If you
update from 0.4.0, 0.4.1 or 0.4.2, the first section is new to you.

### 🚀 Camera and messages open faster (new in 0.4.3)

- **Fixed:** on a TV with many apps, a camera or message sent from the Home screen could wait
  over a minute. Samstream was asking the TV about every installed app to learn which one was
  on screen, at the same time as its regular status check. It now waits at most 6 seconds and
  never starts a second full look while one is running
  ([#7](https://github.com/Mrslimon/samstream/issues/7)).
- The one thing it can miss: an app you opened in the last minute or two may not be noticed
  when a camera comes up on a slow TV.
- **Repeated "Allow?" popups on the TV** named `HomeAssistant` come from Home Assistant's
  built-in *Samsung Smart TV* integration, not Samstream. Samstream replaces it, so disable
  it. The README's installation and troubleshooting sections now say how.
- The README is shorter: a smaller comparison table and grouped installation, setup and
  troubleshooting steps.

### 🖼️ Corner camera fits the box (new in 0.4.3)

- **New:** *Corner camera picture* under Configure → Cameras, with the TV app's three modes: **Fit**
  (the whole picture, with bars if the shape differs, the default), **Fill (crop)** and
  **Stretch**. Before, a camera that was not 16:9 always had bars in the corner box. `play_stream`
  also takes `corner_fit` for one call.
- The corner follows this Home Assistant setting. The TV app's own Fit choice (changed with the
  remote) stays on the TV and is not read by Home Assistant.

### 📺 HDMI names (0.4.2)

- **New:** a setting for TVs whose inputs are called `HDMI1`, not `HDMI 1`. Turn on *HDMI inputs
  without a space* under Configure → Network, and the source list and the dashboard card show
  `HDMI1` to `HDMI4`. Either spelling still works when you choose a source
  ([#9](https://github.com/Mrslimon/samstream/issues/9)).
- With **local control** on, the TV reports the exact names of its inputs itself, and no setting
  is needed.

### 🔐 Security (0.4.1)

- **Sign in with Samsung:** the one-time code is now 16 characters instead of 8, and an address
  that guesses ten wrong codes in a minute is turned away for a while. The code was already
  short-lived and only works on your own network.

### 0.4.0 (earlier today)

Faster app detection on slow TVs, playing or paused read from the TV, and 2017 and 2018 TV
support. Read the 0.4.0 notes below first if you are coming from 0.3.1 or earlier: the media
player is now `playing` or `paused` instead of `on` where the TV can tell, which may change
your automations.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0.

## 0.4.2 (2026-12-02)

0.4.1 and 0.4.2 came out together, so this lists both. If you update straight from 0.4.0, you
get everything below.

### 🔐 Security (from 0.4.1)

- **Sign in with Samsung:** the one-time code is now 16 characters instead of 8, and an address
  that guesses ten wrong codes in a minute is turned away for a while. The code was already
  short-lived and only works on your own network.

### 📺 HDMI names (new in 0.4.2)

- **New:** a setting for TVs whose inputs are called `HDMI1`, not `HDMI 1`. Turn on *HDMI inputs
  without a space* under Configure → Network, and the source list and the dashboard card show
  `HDMI1` to `HDMI4`. Either spelling still works when you choose a source
  ([#9](https://github.com/Mrslimon/samstream/issues/9)).
- With **local control** on, the TV reports the exact names of its inputs itself, and no setting
  is needed. Without local control the TV does not tell Samstream what it calls them, which is
  why this is a setting.

**Coming from 0.3.1 or earlier?** Read the 0.4.0 notes first: the media player is now `playing`
or `paused` instead of `on` where the TV can tell, which may change your automations.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0.

## 0.4.1 (2026-12-02)

A small security release after a review of the integration. Nothing else changes.

- **Sign in with Samsung:** the one-time code is now 16 characters instead of 8, and an address
  that guesses ten wrong codes in a minute is turned away for a while. The code was already
  short-lived and only works on your own network.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0.

## 0.4.0 (2026-12-02)

The stable release of everything tested in the 0.4.0 betas, plus fixes from the reports on them.
Thank you to everyone who tried a beta and sent logs.

**Check your automations:** where the TV can tell, the media player is now `playing` or `paused`
instead of `on`. A condition such as `state: "on"` should become "not `off`". A trigger
`to: "on"`, or the *turned on* device trigger, will not fire when the TV wakes straight into
playback: trigger on `from: "off"` instead.

### ⏯️ Playing or paused

- The media player shows `playing` or `paused`, read from the TV's video decoder, including a
  pause made with the TV's own remote. It follows the TV about a second or two after the picture
  changes. In testing, that short delay was a help: a light that follows `playing` and `paused`
  did not flicker with every press of the remote.
- A video preview on a thumbnail (YouTube, for example) counts as `playing`, because the TV is
  playing it. The Home screen reads `on`.
- Known on a QE55Q64D and a QN800C; other TVs behave as before. Idea and first probe by
  [@Blacksuite](https://github.com/Blacksuite) ([#3](https://github.com/Mrslimon/samstream/pull/3)).

### 📹 Cameras

- A camera opened full screen plays its sound, where the camera has any (a corner camera stays
  silent). Switch it off under Configure → Cameras → Camera sound. Confirmed on a real TV by a
  reporter ([#7](https://github.com/Mrslimon/samstream/issues/7)).
- The first picture arrives sooner, and opening a camera asks the TV what is on screen once.
- **Fixed:** on a TV with many apps that answers slowly, opening a camera or reading the current
  app could take ten seconds or more, because Home Assistant asked about every installed app one
  after another (a minute and a half in one log) and the launch waited in the same queue. It now
  asks about Samstream's own app first, stops at the first app on screen, and on a slow TV checks
  only the apps that were running last time, with a full look every 30 seconds.
- **Fixed:** some 2021 TVs started the app but the action failed, because the TV's reply could
  not be read. Thanks [@Apertur3](https://github.com/Apertur3) for the fix
  ([#8](https://github.com/Mrslimon/samstream/pull/8)).

### 📺 Inputs and older TVs

- **Fixed:** choosing a source now accepts "HDMI1", "hdmi 1" and "HDMI 1" alike, so a TV that
  names its inputs without a space works ([#9](https://github.com/Mrslimon/samstream/issues/9)).
- **2017 and 2018 TVs (beta):** the certificate's device profile is installed before the app,
  which TVs on Tizen 4.0 and older need (the likely cause of `install failed: 118`), and 2017 TVs
  get their theme colors. Not yet confirmed on a real 2017 or 2018 TV; please report what you see
  in [#6](https://github.com/Mrslimon/samstream/issues/6). These TVs have no .NET apps, so native
  notifications and the corner camera are not available there.
- A refused install writes the TV's own install log to the Home Assistant log.

### 🔑 Pairing token

- A new token from the TV is now saved. This may stop the TV asking for permission again after a
  Home Assistant restart.
- The token is hidden in the log. Earlier versions wrote it there with debug logging on, so
  remove it from any older log before sharing it.
- With debug logging on, the log shows how long each step of opening a camera takes.

**Signed in with Samsung before 0.4.0 on a TV from 2018 or earlier?** Open Samstream → Configure →
App signing, sign in again, then press **Install Samstream app**.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0; with *auto-update* on it
updates itself, otherwise accept the *Samstream TV app* update.

## 0.4.0b3 (2026-11-29)

A third beta: camera sound and a faster start. Coming from 0.3.1, read the automation note under
0.4.0b2 first.

- **New:** a camera opened full screen plays its sound, where the camera has any. Switch it off
  under Configure → Cameras → Camera sound. A corner camera stays silent. If a TV or camera
  cannot play the sound, the picture opens without it. Not yet heard on a real TV.
- **Faster picture:** on two test cameras Home Assistant now has the first frame in about 1.3
  seconds with sound (about 2.7 on the first opening after a restart if the video must be
  converted), where it took up to 6. The corner camera starts sooner too.
- **Faster:** opening a camera asks the TV what is on screen once instead of twice, no longer
  waits for a status refresh after waking the TV, and goes full screen after at most 6 seconds
  of waiting for a corner-camera helper that does not start.
- **Fixed:** some 2021 TVs started the app but the action failed, because the TV's reply could
  not be read. Thanks [@Apertur3](https://github.com/Apertur3) for the fix
  ([#8](https://github.com/Mrslimon/samstream/pull/8)).

**After updating, restart Home Assistant.** The TV app must update too (0.16.0).

## 0.4.0b2 (2026-11-29)

A second beta, fixing what testing 0.4.0b1 on a QN800C showed.

**Check your automations:** where the TV can tell, the media player is now `playing` or `paused`
instead of `on`. A condition such as `state: "on"` should become "not `off`". A trigger
`to: "on"`, or the *turned on* device trigger, will not fire when the TV wakes straight into
playback: trigger on `from: "off"` instead. Everything else new since 0.3.1 is under 0.4.0b1.

### ⏯️ Playing or paused

- **Fixed:** Samsung TV Plus read as `paused` while it was playing. It runs on a second video
  decoder, which is now counted too.
- **Fixed:** the state stayed unknown after the TV had been in standby or the TV app had updated,
  until Samstream was opened on the TV. Home Assistant now starts the notifier itself.
- **Faster:** while an app or input is in front, playing or paused is asked every second, so a
  pause shows within a few seconds. This is one small request to the TV; it stops on the Home
  screen, in Samstream and while the TV is off.
- The Home screen reads `on`, also while a preview plays behind it.
- A paused video no longer drops back to `on` now and then (seen with 25 fps video).

**After updating, restart Home Assistant.** The TV app must update too (0.15.1).

## 0.4.0b1 (2026-11-28)

A beta, for testing before 0.4.0.

**Check your automations:** where the TV can tell, the media player is now `playing` or `paused`
instead of `on`. A condition such as `state: "on"` should become "not `off`". A trigger
`to: "on"`, or the *turned on* device trigger, will not fire when the TV wakes straight into
playback: trigger on `from: "off"` instead.

### ⏯️ Playing or paused, read from the TV

- The media player now shows `playing` or `paused`, read from the TV's video decoder, so it needs
  no help from the app. The TV marks which reading it has (`playback_line` attribute) when the
  notifier starts.
- Play/pause and camera takeovers follow what the TV is really doing, including a pause made with
  the TV's own remote.
- Known readings: `sdp_dv` (QE55Q64D) and `sdp_ovde` (QN800C, YouTube). Other TVs behave as before.

Idea, measurements and first probe by [@Blacksuite](https://github.com/Blacksuite)
([#3](https://github.com/Mrslimon/samstream/pull/3)). Thank you!

### 📺 Older TVs: 2017 and 2018 (beta)

Not yet confirmed on a real 2017 or 2018 TV. Please report what you see in
[#6](https://github.com/Mrslimon/samstream/issues/6).

- **Install:** TVs on Tizen 4.0 and older now get the certificate's device profile before the app,
  which they need to accept it. This is the likely cause of `install failed: 118`.
- **Colors:** on 2017 TVs (Tizen 3.0), whose browser is too old for CSS variables, the app now
  gets its theme colors. Some spacing may still look off.
- **No notifier on Tizen 3.0:** these TVs have no .NET apps, so native notifications and the
  corner camera are not available. Messages show full screen in the Samstream app.
- A refused install now writes the TV's own install log to the Home Assistant log.

**Signed in with Samsung before this version?** On a TV from 2018 or earlier, open
Samstream → Configure → App signing and sign in again, then press **Install Samstream app**.
Imported certificates need `device-profile.xml` in the same folder.

**After updating, restart Home Assistant.** The TV app must update too (0.15.0).

## 0.3.1 (2026-11-28)

### 🏠 Back to what you were watching, not Home

- **Fixed:** after a camera had been shown in a corner, a later full-screen camera ended on the
  Home screen instead of returning to the app you were watching. Messages and videos return the
  same way, so they were most likely affected too. The corner box now gets a window of its own,
  which is removed with the box.

Reproduced and checked on a QN800C (Tizen 9). TVs that cannot open a second window draw the box as
in 0.3.0, so on those the fix may not apply.

### 📺 Corner or full screen

- With local control on, an app the TV names in front now counts as something playing, and a second
  camera sent while the box is still up stays in the corner. This is aimed at a report from an S90H
  ([issue #4](https://github.com/Mrslimon/samstream/issues/4)) that is **not yet confirmed fixed**.

**After updating, restart Home Assistant.** The TV app must update too (0.14.1): with *auto-update*
on it installs by itself, otherwise accept the *Samstream TV app* update.

## 0.3.0 (2026-11-28)

### 🪟 The camera in a corner, over what you are watching

**This changes what `play_stream` does by default.** When something is already playing, the camera
now appears in a bordered box in a corner. Nothing pauses or closes, the remote keeps working, and
the box goes away after `duration`, or after 30 seconds.

- **To keep the full-screen camera:** turn off *Show cameras in a corner* under
  **Configure → Cameras**, or add `corner: false` to the action. The dashboard card has a
  *Full screen* tick box.
- **Settings** (Configure → Cameras): corner, box size, time on screen, text position and text
  size. The defaults are top right, a large box and large text. An action can set `corner`,
  `corner_position` and `corner_size`.
- **The TV app must update too** (0.14.0). With *auto-update* on it installs by itself; otherwise
  accept the *Samstream TV app* update, or press **Install Samstream app**. Until then the camera
  opens full screen.
- The old *TV picture in a corner* mode (Live TV and HDMI only) is replaced. Automations that
  still send `tv_corner` keep working: `off` means full screen, a corner name picks the corner.
- With the TV off the camera opens full screen, and so does the Home screen when local control
  can tell it apart.

The box shows about 8 pictures a second without sound, and the TV remote cannot close it. Tried on
a QN800C over YouTube, Live TV and HDMI; **Netflix, The Frame and other models are untried**. If
nothing appears on your TV, use `corner: false` and please open an issue.

### 💬 Text over cameras

- Messages over a camera now sit at the **bottom** of the screen instead of the middle. Position
  (bottom, middle, top) and size (normal, large, extra large) are settings. In the corner box the
  text is at the top or the bottom.

### 🔊 Optical soundbars (a test for issue #5)

With local control on and the sound going to the **optical** output, the volume slider is now hidden
and only volume up and down are offered, because the TV reports volume 0 there. The media player
also has `sound_output` and `sound_output_type` attributes. **Not yet confirmed on a real optical
soundbar.**

## 0.2.8 (2026-11-26)

### 🔢 Local control accepts shorter TV PINs

- **Fixed:** local control setup rejected any PIN that was not 8 digits. A 2026 S90H shows
  **4 digits**, and setup now accepts 4 to 8.

Confirmed by a user: local control sets up on that S90H. TVs with an 8-digit PIN work as before.

Also: the README now shows how to [play a camera only when the TV is already
on](https://github.com/Mrslimon/samstream#-any-home-assistant-camera-on-your-tv).

## 0.2.7 (2026-11-26)

### ↩️ Back to your HDMI input after the camera

For TVs with local control on (the *Local control connected* sensor is on):

- **Fixed:** after a camera, message or video over **HDMI or Live TV**, the TV now switches back
  to that input, both when Home Assistant ends it and when you press Back. Before, it could
  reopen the last app or stay on an empty screen.
- **Fixed:** *TV picture in a corner* is no longer turned off because the TV still listed the
  last app as visible while an input was on screen.

Confirmed by a user on an S90H: returning to the previous screen works as expected.

Without local control nothing changes: Samsung does not tell Home Assistant which input is on.

Also: the `npx samstream-signin` sign-in helper is now on npm (the command used to fail with
a 404).

## 0.2.6 (2026-11-26)

### ⚡ Local control is instant now, even after the TV sits quiet

If your app sensor only moved at every check interval with local control on, this fixes it.

- **Fixed:** a connected TV with nothing new to report was treated as disconnected after a
  minute. The local-control sensor turned off, its entities became unavailable and everything
  fell back to polling.
- **Fixed:** a TV that signed in again within a few seconds could get a connection that never
  subscribed to changes.
- **Better:** channel and picture and sound mode, which the TV does not push, are re-read
  over local control every 20 seconds instead of only when it connects.
- **Fixed:** `app_id` now stays the same ID that `samstream.launch_app` uses (for YouTube,
  `111299001912`) whether it comes from polling or local control. If an automation matched the
  Tizen package ID (like `9Ur5IzDKqV.TizenYouTube`), change it to the number.

Volume and mute on the media player still follow the check interval.

## 0.2.5 (2026-11-25)

### 🔔 Native TV notifications as their own action

- **New:** `samstream.show_notification` shows Samsung's corner notification, with its chime,
  over whatever is playing. Nothing pauses or closes.
- A new README with demo clips of every feature.

## 0.2.4 (2026-11-19)

- **New:** choose how often Home Assistant checks the TV (3 to 300 seconds).
- **Better:** with local control, on and off are picked up right away.
- **Better:** door cameras start faster.
- 🎨 New icon and logo.

## 0.2.3 (2026-11-10)

- 🔒 Security hardening: tighter checks on file paths and `play_stream`, no more reaching into
  go2rtc, and more secrets removed from diagnostics.

## 0.2.2 (2026-11-04)

- **Fixed:** local-control pairing finds the TV again when a retry is needed.

## 0.2.1 (2026-11-04)

- **Fixed:** camera video whose H.264 level the TV cannot play is converted automatically.
- **Better:** Left and Right in camera setup step through a fixed, ordered list from the start.
- New icon, and the license is now Apache-2.0.

## 0.1.0 (2026-11-04)

- 🎉 First public release.
