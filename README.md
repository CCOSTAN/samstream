<p align="center">
  <img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/custom_components/samstream/brand/icon@2x.png" width="200" alt="Samstream">
</p>

<h1 align="center">Samstream</h1>

<p align="center">
  <b>Your Samsung TV, fully inside Home Assistant.</b><br>
  Cameras on the big screen, native TV notifications, live full-screen messages, a touchpad,<br>
  Frame art and app-aware automations, with optional local OCF control and no cloud.
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Default-41BDF5.svg" alt="HACS Default"></a>
  <a href="https://github.com/Mrslimon/samstream/releases/latest"><img src="https://img.shields.io/github/v/release/Mrslimon/samstream" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue.svg" alt="Apache 2.0"></a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=Mrslimon&repository=samstream&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open Samstream in HACS"></a>
</p>

<table>
  <tr>
    <th width="50%">📹 Any camera on the big screen</th>
    <th width="50%">🚨 Full-screen messages, live</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/camera-stream.gif" width="400" alt="A door camera opened on the TV from Home Assistant"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/fullscreen-message.gif" width="360" alt="A full-screen message on the TV"></td>
  </tr>
  <tr>
    <th>🪟 In a corner, over what you watch</th>
    <th>🔔 Native Samsung notifications</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/corner-camera.gif" width="400" alt="A YouTube video playing while the door camera appears in a corner box over it"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/native-notification.jpg" width="400" alt="A native TV notification with custom text"></td>
  </tr>
  <tr>
    <th>⚡ Turn the TV on from Home Assistant</th>
    <th>🍿 Open Netflix, the lights go cinema</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/turn-on.gif" width="400" alt="The TV waking from a Home Assistant dashboard"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/netflix-cinema.gif" width="380" alt="Netflix launched from the Samstream card while an automation switches the lights off"></td>
  </tr>
  <tr>
    <th colspan="2">🖼️ The Frame: change your art from Home Assistant</th>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/frame-art-mode.gif" width="300" alt="Picking a different artwork on The Frame from a Home Assistant dashboard, and the TV changing"></td>
  </tr>
</table>

## Table of contents

- [Why Samstream](#why-samstream)
- [See it in action](#see-it-in-action)
- [Installation](#installation)
- [Supported devices](#supported-devices)
- [Configuration](#configuration)
- [Entities](#entities)
- [Actions](#actions)
- [More ideas](#more-ideas)
- [Removing a TV](#removing-a-tv)
- [Data updates](#data-updates)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Changelog](#changelog)
- [Development](#development)
- [Credits](#credits)
- [License](#license)

## Why Samstream

Samstream is more than a remote: it puts things **on** the screen. It ships its own signed Tizen app, installed for you by Home Assistant, and hands the
TV back to what you were watching when it is done.

| | Samstream | [Samsung Smart TV](https://www.home-assistant.io/integrations/samsungtv/) (built in) | [SamsungTV Smart](https://github.com/ollo69/ha-samsungtv-smart) | [TheFab21 fork](https://github.com/TheFab21/ha-samsungtv-smart) |
|---|:---:|:---:|:---:|:---:|
| Power, volume, mute, keys, app launching | ✅ | ✅ | ✅ | ✅ |
| Know which app is on screen | ✅ (any app, also on slow TVs) | – | ✅ | ✅ |
| Open web links and YouTube videos | ✅ | – | ✅ | partial |
| Home Assistant as the TV's local OCF (SmartThings protocol) endpoint | ✅ | – | – | – |
| Live **camera streams** on the TV, with sound | ✅ | – | – | – |
| **Camera in a corner** while the app keeps playing ([details](#-in-a-corner-over-what-you-are-watching)): 4 corners, 3 sizes, over whatever is playing | ✅ | – | – | – |
| Corner picture **fit, fill or stretch**, per TV or per call (new in 0.4.3) | ✅ | – | – | – |
| **Text over the camera**, with its position and size | ✅ | – | – | – |
| **Full-screen messages**, with text you can update live | ✅ | – | – | – |
| Message **sound**: a chime from the media library or text-to-speech | ✅ | – | – | – |
| **Native TV notification** with your own text | ✅ | – | – | – |
| **Return** to what was playing afterwards: reopens the app and resumes it, or turns the TV off again if it was off | ✅ | – | – | – |
| **Touchpad** / pointer control and an on-screen keyboard | ✅ | – | – | – |
| **Playing / paused** state, read from the TV itself ([details](#%EF%B8%8F-playing-or-paused-read-from-the-tv)) | ✅ on [supported models](#%EF%B8%8F-playing-or-paused-read-from-the-tv) | – | – | – |
| Real **inputs and HDMI names** as sources, and Picture / Sound mode selects (with local control) | ✅ | – | – | – |
| **Frame art** from HA | list, show, upload, crop, mattes | – | on/off | list, upload, mattes, slideshow, brightness |
| Signs and installs its own TV app from Home Assistant, with **per-user Samsung sign-in** | ✅ | – | – | – |
| English and Arabic UI, right to left included | ✅ | – | – | – |

<sub>✅ documented by the project · – not found in its documentation. Based on each project's own
README or docs page, checked November 2026. Something out of date? Please open an issue.</sub>

### The local part

SmartThings controls Samsung TVs over **OCF**. We reverse engineered the TV's side of it so
that **Home Assistant itself is the endpoint the TV connects to**: the app on screen, the input
and power changes are pushed the moment they happen, without Samsung's cloud.

It is optional, and it has one trade-off: while it is on, the SmartThings app cannot control
that TV. One click releases the TV back to SmartThings. Everything else in Samstream works
without it.

## See it in action

### 📹 Any Home Assistant camera, on your TV

Samsung TVs do not take your camera streams by themselves. Samstream's TV app does: pick a
camera, add a line of text, and the TV shows it, then goes back to what was playing. It turns
the TV on first if needed.

<p align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/camera-stream.gif" width="400" alt="A door camera opened on the TV from the Samstream card, with a text overlay"></p>

```yaml
automation:
  - alias: "Doorbell camera on the living room TV"
    triggers:
      - trigger: state
        entity_id: binary_sensor.front_door_motion
        to: "on"
    actions:
      - action: samstream.play_stream
        target:
          entity_id: media_player.living_room_tv
        data:
          camera: camera.front_door
          label: "Front door"
          message: "Someone is at the door"
          duration: 30
```

Only want it when the TV is already on? Wrap the action in a condition. Anything else in the
automation, such as a phone notification, still runs:

```yaml
    actions:
      - if:
          - condition: not
            conditions:
              - condition: state
                entity_id: media_player.living_room_tv
                state: ["off", "unavailable"]
        then:
          - action: samstream.play_stream
            target:
              entity_id: media_player.living_room_tv
            data:
              camera: camera.front_door
              duration: 30
```

A Frame counts as on while it shows art. With local control, you can also require its Art Mode
switch to be `off`.

### 🪟 In a corner, over what you are watching

When something is already playing, the camera appears in a bordered box in a corner. The video
underneath keeps playing, the remote keeps controlling it, and the box goes away by itself.

<p align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/corner-camera.jpg" width="600" alt="A photo of a TV playing a video, with the door camera and a caption in a box at the top right"></p>

This is the default: a large box at the top right, large text at the bottom, for 30 seconds.
Change the corner, the box size, where the text sits, how big it is and how long the box stays
under **Configure → Cameras**. An action can override some of these:

```yaml
actions:
  - action: samstream.play_stream
    target:
      entity_id: media_player.living_room_tv
    data:
      camera: camera.front_door
      message: "Someone is at the door"
      corner: true                 # false: always full screen
      corner_position: top_left    # top_left, top_right, bottom_left, bottom_right
      corner_size: medium          # small, medium, large (default)
      corner_fit: fill             # contain (default), cover (crop) or fill (stretch)
      duration: 30
```

With the TV off, the camera opens full screen. So does the Home screen when local control can
tell it apart; without it, the corner is used there too. If the TV refuses the corner box (an
older TV app, say), the camera opens full screen instead.

For the full-screen camera, `fit: contain | cover | fill` sets the picture for that call only (a
square doorbell on a 16:9 TV, say), and `hud: false` hides the LIVE badge, clock and remote hints
until a key is pressed. Neither changes what the remote's Up key has saved.

Good to know:

- The box shows fast pictures (about 8 a second), not video, and has no sound.
- The TV remote cannot close it. It ends after `duration` (or the configured time, 30 seconds by
  default), or with `samstream.stop_stream`.
- Tried on a QN800C over YouTube, Live TV and HDMI. Netflix, The Frame and other models have
  not been tried yet: reports are welcome. If nothing appears on your TV, set `corner: false`
  or turn the option off.

### 🚨 Full-screen messages you can rewrite while they are showing

Info, warning, alert or success cards, with a chime or text-to-speech. Change the text as often
as you like without reloading anything: show "Someone is at the door" now, and the AI
description of the visitor when it arrives.

<table>
  <tr>
    <th width="50%">Show it</th>
    <th width="50%">Update it live</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/fullscreen-message.gif" width="360" alt="A full-screen warning message sent to the TV"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/update-message.gif" width="380" alt="The text of the message changing while it stays on screen"></td>
  </tr>
</table>

```yaml
actions:
  - action: samstream.show_message
    target:
      entity_id: media_player.living_room_tv
    data:
      title: "Front door"
      message: "Someone is at the door"
      severity: warning
      duration: 60
      return_to_previous: true   # reopen and resume what was playing
  - delay: "00:00:05"            # ...your AI analysis runs here
  - action: samstream.update_message
    target:
      entity_id: media_player.living_room_tv
    data:
      message: "A courier is holding a parcel"
```

The same `update_message` changes the text over a camera too.

### 🔔 Native Samsung notifications

Samsung's own corner popup, with its chime, drawn **over whatever is playing**. Nothing pauses,
nothing closes.

<p align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/native-notification.jpg" width="600" alt="A photo of a TV with Samsung's notification popup at the top right reading Movement at the door"></p>

```yaml
actions:
  - action: samstream.show_notification
    target:
      entity_id: media_player.living_room_tv
    data:
      title: "Washing machine"
      message: "The laundry is done"
      icon: washer              # optional, see the list below
    continue_on_error: true   # a TV that is off must not stop the automation
```

Two optional fields change the picture beside the text:

- `icon` picks one of the bundled pictures: `samstream` (the default), `rocket`, `camera`,
  `leak`, `door`, `window`, `washer`, `doorbell`, `motion`, `smoke`, `fire`, `bell`, `warning`,
  `info`, `bulb`, `thermometer`, `package`, `kitchen` or `car`.
- `image` is an `http://` or `https://` address of a picture, for example a camera snapshot
  (`http://homeassistant.local:8123/local/front-door.jpg`). The TV downloads it and shows it
  instead of the icon. If the TV cannot fetch it, the notification still appears, with the icon.
  Other kinds of address (`file:`, `javascript:` and so on) are refused.

The notification's own picture is a small thumbnail. To show a **bigger picture**, add
`image_size`:

```yaml
    data:
      title: "Front door"
      message: "Someone is at the door"
      image: "http://homeassistant.local:8123/local/front-door.jpg"
      image_size: large        # thumbnail (the default), small, medium or large
      image_position: center   # top_left, top_right, bottom_left, bottom_right or center
      image_fit: contain       # contain, cover or fill
      chime: true              # Samsung's notification sound
      duration: 20             # seconds
```

- `thumbnail` is the notification's own picture, with the Samsung chime.
- `small`, `medium` and `large` show the picture in a box over the screen, the same sizes as the
  corner camera, in a card that looks like Samsung's own toast, with your title, icon and message
  under it. It is drawn by the Samstream app, so it plays the TV's notification sound itself
  (`chime: false` for silence), and it goes away after `duration` seconds (the **Cameras**
  setting if left empty).
- `image_position` and `image_fit` also default to the **Cameras** setting. `contain` shows the
  whole picture with bars if needed, `cover` fills the box and crops the rest, `fill` stretches it.
- The picture is a JPEG or PNG of at most 8 MB. If the TV cannot fetch it, or the app on the TV
  is too old to draw it, you get the ordinary notification with the icon instead.
- The box is a window of its own, and over the **Home screen** a Frame left Home for the channel
  behind it (Samsung TV Plus) when one opened. So when the TV was on Home, Samstream presses
  **Home** again a few seconds after the box is gone, but only if the TV did leave Home for
  Samsung TV Plus or Live TV and is still there. If you opened an app or an input yourself in the
  meantime, or the TV was not on Home to begin with, nothing is pressed. For no jump at all, use the plain notification
  (`thumbnail`) on Home.

The pictures ship inside the notifier, so after updating Samstream, press **Install Samstream
app** once more to put the new ones on the TV.

The TV must be on, and the Samstream app must have been opened once since the TV last
restarted. If you would rather always get *something* on screen, use `notify.send_message` on
the TV's notify entity: it sends the native notification and falls back to a short full-screen
message.

### 🎬 Automations that know what you are watching

`sensor.<tv>_current_app` names the app on screen. Start Netflix and the room becomes a cinema;
leave it and the lights come back.

```yaml
automation:
  - alias: "Cinema mode"
    triggers:
      - trigger: state
        entity_id: sensor.living_room_tv_current_app
        to: "Netflix"
    actions:
      - action: light.turn_off
        target:
          area_id: living_room

  - alias: "Lights back after Netflix"
    triggers:
      - trigger: state
        entity_id: sensor.living_room_tv_current_app
        from: "Netflix"
    actions:
      - action: light.turn_on
        target:
          area_id: living_room

  - alias: "TV muted: bring up a soft light"
    triggers:
      - trigger: state
        entity_id: media_player.living_room_tv
        attribute: is_volume_muted
        to: true
    actions:
      - action: light.turn_on
        target:
          entity_id: light.living_room_lamp
        data:
          brightness_pct: 20
```

It works the other way too: open any installed app from a script, a button, a voice command or
the card.

```yaml
actions:
  - action: samstream.launch_app
    target:
      entity_id: media_player.living_room_tv
    data:
      app_id: "3201907018807"   # Netflix
```

### ⏯️ Playing or paused, read from the TV

Apps on the TV do not tell Home Assistant whether they are playing. Samstream's notifier reads it
from the TV's video decoder instead, so it needs no help from the app. The media player shows
`playing` or `paused`, and `on` on the Home screen, when no video is running or when the TV
cannot tell. Menus that play previews by themselves read as `playing`.

```yaml
automation:
  - alias: "Movie paused: lights up"
    triggers:
      - trigger: state
        entity_id: media_player.living_room_tv
        to: "paused"
        for: 1
    actions:
      - action: light.turn_on
        target:
          area_id: living_room
        data:
          brightness_pct: 40

  - alias: "Movie playing: lights down"
    triggers:
      - trigger: state
        entity_id: media_player.living_room_tv
        to: "playing"
    actions:
      - action: light.turn_off
        target:
          area_id: living_room
```

The TV marks which decoder reading it has as soon as the notifier starts; there is nothing to set
up. The media player's `playback_line` attribute names it:

| `playback_line` | Measured on | Checked with |
|---|---|---|
| `sdp_dv` | QE55Q64D (Tizen 9), by [@Blacksuite](https://github.com/Blacksuite) | Netflix, YouTube, Plex, Live TV, HDMI, with their own probe app |
| `sdp_ovde` | QN800C (Tizen 9) | YouTube (playing, paused), Samsung TV Plus (playing), app menus; HDMI not yet |
| no attribute | the TV cannot tell, or the notifier is not running | the media player stays `on` / `off` |

Good to know:

- While Samstream shows its own camera or message, the media player stays `on`.
- Where the TV can tell, the state is `playing` or `paused` rather than `on`: in automations,
  test for "not `off`", and trigger on `from: "off"` to catch the TV turning on.
- While an app or input is in front, the state is asked every second. Turning on and changing
  apps follow the check interval (10 seconds by default, down to 3 under
  **Configure → Network**).
- It needs the notifier, which Home Assistant starts when it finds the TV on without it. That
  needs Developer Mode and app signing set up in Home Assistant.
- The thresholds are model specific. If your TV reports the wrong state, open an issue with the
  integration's diagnostics, which include the reading and its rate.

### 🎮 A real remote and a touchpad

The dashboard card has the D-pad, OK, Back, Home, Menu, volume, mute, every installed app with
its logo, typing (Arabic included) and a touchpad that moves the TV's pointer. Show only the
parts you want, in any order.

<table>
  <tr>
    <th width="50%">Remote</th>
    <th width="50%">Touchpad pointer</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/remote.gif" width="380" alt="Navigating the TV with the remote buttons on the card"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/touchpad.gif" width="380" alt="Moving the TV pointer by dragging on the card's touchpad"></td>
  </tr>
</table>

Add it from the dashboard's card picker (**Samstream**), or as `type: custom:samstream-card`.

### 🔗 Send links to the TV

A YouTube link plays that video in the TV's own YouTube app (Home Assistant needs internet for
this). Any other link opens in the TV's browser.

```yaml
actions:
  - action: samstream.open_url
    target:
      entity_id: media_player.living_room_tv
    data:
      url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
```

Your own videos play too: pick anything from Home Assistant's media library.

### 🖼️ The Frame: your art, your frame

- Browse the artwork stored on the TV, with thumbnails, and show any piece.
- Upload your own picture from Home Assistant: drag to crop, zoom, pick the border (matte)
  style and colour, and preview it before it reaches the TV.
- Change the border of a stored artwork, toggle Art Mode, and schedule it all.

```yaml
actions:
  - action: samstream.upload_art
    target:
      entity_id: media_player.frame_tv
    data:
      path: "www/art/sunset.jpg"
      show: true
  - action: samstream.select_art
    target:
      entity_id: media_player.frame_tv
    data:
      content_id: "MY_F0003"
      matte: "shadowbox_sand"
```

### And more

- ⏯️ **Playing or paused**, read from the TV itself, on [supported
  models](#%EF%B8%8F-playing-or-paused-read-from-the-tv).
- ↩️ **Seamless takeover.** Samstream pauses what you were watching, shows the camera or
  message, then reopens the app and resumes it, switches back to HDMI or Live TV (with
  local control), or switches the TV off again if it was off.
- 🗣️ **Voice bridge.** Each TV can have a webhook; whatever calls it is routed through Assist
  and the answer is shown or spoken.
- 📦 **Easy install and updates.** Home Assistant installs the TV app, signed with your own
  Samsung certificate, and offers new versions as a regular `update` entity.
- 🌍 **English and Arabic**, right to left included.

## Installation

[![Open Samstream in the store](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Mrslimon&repository=samstream&category=integration)

1. **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS**: search **Samstream**,
   **Download**.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Samstream.**

Not in the search? Store **⋮ → Custom repositories**, add `https://github.com/Mrslimon/samstream`
as an **Integration**, and install from there. Manual install: copy `custom_components/samstream`
into `config/custom_components/`, then do steps 2 and 3.

> **Already have the built-in *Samsung Smart TV* integration for this TV?** Disable it. Samstream
> replaces it, and it is the usual cause of repeated "Allow?" popups on the TV.

## Supported devices

- **Tested:** 2023 QN800C and 2024 Frame (Tizen 9). TVs from 2019 (Tizen 5+) should work.
- **2020 Q70T (QN65Q70TAFXZA):** Confirmed that the native notifier installs and displays a
  live corner camera preview while Roku plays over HDMI (locally patched Samstream 0.4.4).
- **2017 and 2018 (Tizen 3 and 4):** supported since 0.4.0, not yet confirmed on hardware. They
  have no .NET apps, so no native notifications or corner camera. 2016 and older: untested.
- **Local control (OCF)** needs the TV's SmartThings service, which very old models lack. They
  work with everything else.

On the TV you need:

- **Developer Mode** (so Home Assistant can install the app).
- A free **Samsung account** sign-in, once per Home Assistant.
- **Power On with Mobile** (Wake-on-LAN), to wake a sleeping TV.

## Configuration

Everything is set up through the UI; there is no YAML configuration.

**Adding a TV:**

1. Enter the TV's IP (or pick it from discovery).
2. **Developer Mode:** Home Assistant checks it can install over `sdb`. If not, it shows the
   exact screen to set, with the IP split into the TV's four boxes (reversed for right-to-left
   menus).
3. **Samsung sign-in**, once: issues the certificate the TV app is signed with. It covers every
   TV afterwards, lasts a year, and warns before it expires.
4. The Samstream TV app installs by itself.
5. **Local control (optional):** pair with an on-screen PIN. If Home Assistant cannot reach the
   TV directly (a container without host networking), it offers a small helper to run once
   from a computer on the TV's network.

**Options** (Configure on an added TV), by section:

| Section | Parameters |
|---|---|
| Network | the TV's IP, Wake-on-LAN target, how often to check the TV |
| App signing | re-run the Samsung sign-in; import/export certificates |
| TV app | extra apps to pin, UI language, theme, auto-update |
| Local control | pair / reconnect / release; port and advertised host, for unusual networks |
| Voice bridge | turn the per-TV webhook on/off, show the reply on the TV |
| Playback | resume playback after a takeover; what "off" means on a Frame (fully off or Art Mode) |
| Cameras | the cameras in the TV app; corner view on or off, corner, box size, how the picture fills it (fit, fill or stretch), time on screen; text position and size |

## Entities

One device per TV. `has_entity_name` throughout, so names read as *TV name: entity name*.

| Platform | Entities |
|---|---|
| `media_player` | The TV itself: power, volume, mute, source, app, playback keys, and [playing or paused](#%EF%B8%8F-playing-or-paused-read-from-the-tv) where the TV can tell. The target for every [action](#actions). |
| `binary_sensor` | Developer Mode, Samstream app installed, Local control connected, TV camera privacy shutter, Energy saving (TV menu), Energy saving mode (SmartThings), Motion, and (local control) accessibility toggles: Voice guide, High contrast, Colour inversion, Greyscale |
| `sensor` | Developer host IP, Current app, TV settings (plus one hidden sensor per Quick Settings item: picture mode, sound mode, sleep timer and so on), and (local control) Channel, Ambient light, Sound detected, Remote battery (disabled by default), Wi-Fi signal, Screen orientation |
| `select` | (local control) Input, Picture mode, Sound mode, Sound output, listed by the TV's own names |
| `switch` | Art Mode (Frame, with local control) |
| `button` | Install Samstream app, Download app logos, Refresh TV settings, Return to previous, Guide, Channel list, Sources, Menu, Home screen |
| `update` | Samstream TV app: installed version vs. the one bundled in this integration; `install` updates it in place |
| `notify` | `notify.send_message` shows a native TV notification, or a short full-screen message if the TV cannot take one |

Entities marked *local control* need it paired; without it they stay unavailable rather than
failing. Most of them are also unavailable while the TV is off.

- **Energy saving (TV menu)** is the TV's own *Energy Saving Solution* item from its Quick
  Settings. It is read only when you press **Refresh TV settings** (or call
  `samstream.refresh_settings`), never polled, so it shows the value as of that press; its
  `last_refreshed` attribute says when. Local control is not needed.
- **TV settings** holds everything that read returned, one attribute per Quick Settings item
  (`energysavingsolution`, `picturemode`, `soundmode`, `soundoutput`, `aitech` for AI mode,
  `gamemode`, `sleeptimer`, `subtitle`, `picture_setup` for brightness, and `auracast` where
  the TV has it). Its state is the time of the last refresh. The Wi-Fi network name and
  Bluetooth devices from that list are left out, and so are items the TV sends as a single
  greyed-out entry (the QN800C sends its picture mode that way; use the Picture mode select
  instead).
- **Energy saving mode (SmartThings)** is a different value: the energy-saving field
  SmartThings reports over local control. It does not follow the menu item above (on a 2024
  Frame the menu said On while this said off). While the TV is off it still shows what the TV
  last reported, as long as the TV keeps its local-control connection.
- **Remote battery** is disabled by default: the tested TVs (QN800C, 2024 Frame) list a
  battery resource but never answered it, so the sensor could only show unavailable. Enable
  it if your TV reports one.

## Actions

All target a `media_player.*` entity. The full field reference is in Developer Tools → Actions
(or `services.yaml`).

| Action | What it does |
|---|---|
| `samstream.show_notification` | Samsung's own corner notification with a chime, over whatever is playing, with an optional `icon` or `image` (small thumbnail, or a bigger box with `image_size`). |
| `samstream.show_message` | Full-screen info/warning/alert/success card, with a sound (media library chime or TTS) and a duration. |
| `samstream.update_message` | Changes the text shown over a camera or message, without reloading. |
| `samstream.play_stream` | Opens Samstream and plays a camera (turning the TV on first if needed), with an optional message and duration. With something already playing it appears in a corner over it, unless `corner: false`. |
| `samstream.stop_stream` | Removes the corner camera, or returns to what was on before (reopens and resumes the app, or powers off again). |
| `samstream.launch_app` | Opens an app, or brings it to the front. |
| `samstream.close_app` | Closes an app; the TV returns to what was on screen before. |
| `samstream.open_url` | Opens a link: YouTube links play in the YouTube app, anything else opens in the TV's browser. |
| `samstream.send_keys` | Presses remote keys in sequence (`KEY_HOME`, `KEY_DOWN`, ...). |
| `samstream.hold_key` | Presses and holds one key, for long-press menus or fast seeking. |
| `samstream.send_text` | Types into the TV's on-screen keyboard (open the field first). |
| `samstream.pointer` | Moves the TV's pointer and/or clicks, in apps that show one (the web browser). |
| `samstream.art_mode` | Frame: toggles between normal TV and Art Mode. |
| `samstream.list_art` / `select_art` / `upload_art` | List stored Frame artwork (with thumbnail links, for a dashboard picker), show one by content id, or upload a new image. |
| `samstream.install_app` / `uninstall_app` | Installs/removes the signed Samstream app over Developer Mode; returns the TV's log. |
| `samstream.local_control_request` | Advanced: a raw `get`/`post`/`push`/`reply` against one of the TV's local-control resources. Needs local control on. |
| `samstream.refresh_settings` | Reads the TV's Quick Settings now (as the **Refresh TV settings** button does) and returns them; updates Energy saving (TV menu) and TV settings. |

## More ideas

- **Whole-home alerts:** a leak, a smoke alarm or an open door as a full-screen alert with a
  chime or TTS, on every TV at once.
- **Quiet reminders:** laundry done, parcel arrived or dinner ready as a native notification
  that does not interrupt the film.
- **Frame as ambient display:** rotate curated artwork on a schedule, or drop into Art Mode
  once the room goes quiet:

```yaml
automation:
  - alias: "Frame: Art Mode once the living room goes quiet after sunset"
    triggers:
      - trigger: state
        entity_id: binary_sensor.living_room_presence
        to: "off"
        for: "00:10:00"
    conditions:
      - condition: sun
        after: sunset
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.living_room_frame_art_mode
```

## Removing a TV

Delete the device as usual (**Settings → Devices & services → Samstream → the TV → ⋮ →
Delete**). If local control is paired, Samstream first hands the TV back to SmartThings
(`doxm`/`pstat` ownership release) before the device disappears, so the TV is never left
owned by a Home Assistant that no longer has it configured. If the TV can't be reached at
that moment, removal still proceeds: a **Repairs** entry explains that the release couldn't
be confirmed and what to do (retry while it's awake, or remove it from the SmartThings app).

The same release happens if you just turn local control off from **Configure → Local
control → Remove**, without deleting the device.

## Data updates

- The media player and most sensors check the TV every 10 seconds (power, volume, mute,
  current app, playing or paused); change this from 3 to 300 seconds under **Configure → Network**. The app list
  refreshes every 6 hours, or on demand.
- With **local control** paired, the TV connects to Home Assistant's local OCF endpoint and
  pushes changes as they happen (power, input, app on screen and most diagnostic sensors).
  What it does not push (channel, picture and sound mode) is re-read every 20 seconds. Volume
  and mute still follow the check interval while the TV answers it.
- Camera streams, messages and notifications are sent when an automation calls them.
- The TV's Quick Settings (Energy saving (TV menu), TV settings) are read only when
  **Refresh TV settings** is pressed or `samstream.refresh_settings` runs.

## Known limitations

Samsung's TVs set some hard limits. Samstream works around what it can; these remain.

**On the TV**

- **Native notifications need a running notifier.** It starts with the Samstream app, so open
  the app once after the TV restarts. A corner camera also starts it when needed (Developer Mode
  and app signing set up in Home Assistant). Notifications show only while the screen is on.
- **The corner camera is pictures, not video.** The TV's video decoder belongs to the app
  underneath, so the box shows about 8 pictures a second without sound, and the remote cannot
  close it. The text sits at its top or bottom (*Middle* counts as bottom).
- **No exact volume over an optical soundbar.** The cable carries sound one way and the TV
  reports volume 0, so with local control the volume slider is hidden while the output is
  optical; volume up and down remain. Whether they move the soundbar depends on your setup.
- **Playing or paused is known only on some TVs.** It comes from the video decoder and the
  readings differ by model ([details](#%EF%B8%8F-playing-or-paused-read-from-the-tv)). Where the TV
  cannot tell, Samstream pauses the app and presses Play afterwards; a pause made through Home
  Assistant is remembered, but one made with the TV's own remote is not. Turn off *Resume
  playback afterwards* if that resumes apps you had paused.
- **Live TV and HDMI look like "the last app"** without local control. The TV keeps reporting
  the last app as visible after you switch to Live TV or an input, so going back can reopen
  that app instead of staying on Live TV. With local control, Samstream switches back to the
  input.
- **Typing needs the TV's own keyboard.** *Type on TV* works in the browser and sign-in
  fields; apps with their own on-screen keyboard (YouTube) ignore it.
- **The pointer needs an app that shows one** (the web browser). Elsewhere a click opens the
  TV's own pointer panel.
- **Camera sound plays full screen only**, sent to the TV as AAC; a corner camera is silent.
  Switch it off under **Configure → Cameras → Camera sound**. Video is H.264, or H.265
  where the TV supports it; MJPEG cameras are not supported.
- **Local control depends on the TV's SmartThings service**, which some very old models lack
  or disable; those TVs work with everything except the local-control entities and the
  push-based updates.

**Setup**

- **Developer Mode is required** to install the TV app, and it allows **one** computer: its
  host IP must be Home Assistant's. After turning it on or changing the IP, the TV needs a
  full restart (hold the power button; on The Frame, unplug it for 30 s).
- **Right-to-left menus** (Arabic and others) can store the Developer Mode IP backwards on
  some models; Home Assistant detects this and explains the fix.
- **Samsung certificate:** a free Samsung account sign-in issues it, valid for a year
  (Home Assistant warns before it expires). Each new TV needs one more sign-in; it then
  covers every TV.
- **Waking the TV** needs *Power On with Mobile* (Wake-on-LAN) on the TV. With Home Assistant
  in Docker, discovery and Wake-on-LAN broadcasts may not reach the TV: add the TV by IP and
  set the Wake-on-LAN target under *Configure → Network*.
- **The dashboard card** appears once a TV is added (Home Assistant loads the integration
  only then).
- **App logos** come from each app's public website icon; apps without a known site keep a
  letter tile, and you can add your own image.

## Troubleshooting

**The TV keeps asking "Allow?"**

- A popup named `HomeAssistant` comes from Home Assistant's built-in *Samsung Smart TV*
  integration, not Samstream (ours is `Home Assistant Samstream`). Samstream already does
  everything it does, so remove it: **Settings → Devices & services → Samsung Smart TV →
  ⋮ → Disable** (or Delete), then clear old `HomeAssistant` entries in the TV's *Device
  Connection Manager*. Point any automation that used its `media_player` at Samstream's.

**A camera or message is slow to open**

- Slow only from the Home screen? Samstream has to find out which app is on screen, and a TV
  with many apps answers slowly. Since 0.4.3 it waits at most 6 seconds.
- A slow *current app* sensor: lower the check interval under **Configure → Network**.

**A camera does not show, and the log says `Refused a request from the Samstream TV app`**

- The TV app's requests are answered only when they come straight from the TV's own address.
  A reverse proxy, NAT (a guest or NATed VLAN), or a container network that hides the source
  address (Docker Desktop on Windows or macOS, rootless Docker or Podman) gets in the way. Set
  Home Assistant's **internal URL** (Settings → System → Network) to Home Assistant's own IPv4
  address and port, let the TV connect to it without NAT, and give a Home Assistant container
  host networking. The log line names the address the request came from.

**Install and setup**

- **"The TV did not show the notification":** turn the TV on, open the Samstream app once, try
  again. Still failing: press **Install Samstream app** on the device page.
- **"Developer Mode needed" keeps showing:** the host IP in the TV's Developer Mode screen
  must match Home Assistant's LAN address exactly, and the TV needs a full restart after
  changing it. The repair card spells out the IP, reversed for right-to-left menus.
- **`install failed: 118`, or a newly added TV won't install:** sign in again under
  **Configure → App signing → Sign in with Samsung**. A certificate only covers the TVs it was
  issued for. On a 2017 or 2018 TV, if it still fails, attach the TV log from the Home Assistant
  log to an issue.

**Local control**

- **Won't connect:** the TV must reach Home Assistant on `5684/tcp`. In Docker, publish that
  port or use host networking; a **Repairs** entry names the fix.
- **Worked, then stopped:** open **Configure → Local control** and pair again (the TV was reset
  or re-added in SmartThings).
- **"No server Finished from the TV", even after a power cycle:** add the TV in the SmartThings
  app, remove it again right away, then pair again. That resets what a power cycle does not.

**Reporting a bug:** attach **Download diagnostics** (Settings → Devices & services → Samstream →
the TV → ⋮). Secrets are removed.

## Changelog

What changed in each release: [CHANGELOG.md](CHANGELOG.md).

## Development

| Path | What | Stack |
|---|---|---|
| `custom_components/samstream/` | HA integration | Python 3.14, async |
| `lib/aiosamstream/` | Protocol library (TV control, local-control/OCF client and cloud, pure-Python sdb, wgt signing, WoL), published to PyPI | Python, `py.typed` |
| `tv-app/` | Samstream Tizen web app (AVPlay player + overlay) and the native notifier | TypeScript, Vite, .NET |
| `card/` | Optional Lovelace card | Lit, TypeScript |
| `tests/` | Integration tests (pytest-homeassistant-custom-component) | |

```sh
uv sync                       # lib + lint/type tools
uv run pytest lib/aiosamstream/tests
uv run ruff check . && uv run mypy lib/aiosamstream/src

cd tv-app && npm install
npm run typecheck && npm test && npm run build   # dist/ = unsigned wgt contents
```

Integration tests need Home Assistant, which does not install on native Windows:
run `uv sync --all-groups && uv run pytest` in WSL/Linux/CI, or against a dev HA instance
with `scripts/ha_dev.py test`.

See [docs/plan.md](docs/plan.md) for the fuller research notes, architecture and roadmap.

## Credits

Built with help of [Claude](https://claude.ai).

It builds on the work of others:

- [Tizen Notifier](https://github.com/busycursor/tizen-notifier) by busycursor (MIT), which
  inspired the corner camera. Samstream's overlay window follows its approach
  ([license notice](custom_components/samstream/bundled/THIRD-PARTY-NOTICES.md)).
- [Fluent UI Emoji](https://github.com/microsoft/fluentui-emoji) by Microsoft and
  [Tabler Icons](https://github.com/tabler/tabler-icons) by Paweł Kuna (both MIT), the pictures
  you can choose for a notification
  ([license notice](tv-app/notifier-dotnet/res/icons/THIRD-PARTY.md)).
- [samsungtvws](https://github.com/xchwarze/samsung-tv-ws-api) for the TV's WebSocket and REST APIs.
- [Apps2Samsung](https://github.com/Apps2Samsung/Apps2Samsung) and
  [Jellyfin2Samsung](https://github.com/Jellyfin2Samsung/Samsung-Jellyfin-Installer), whose
  per-user Samsung certificate technique Samstream follows.
- [Readex Pro](https://fonts.google.com/specimen/Readex+Pro) (SIL Open Font License) for Arabic
  and Latin text on the TV.

### Contributors

- [ssander96](https://github.com/ssander96) asked for the corner camera
  ([#4](https://github.com/Mrslimon/samstream/issues/4)) and pointed to Tizen Notifier.
- [Apertur3](https://github.com/Apertur3) fixed app launches on TVs whose reply could not be
  read ([#8](https://github.com/Mrslimon/samstream/pull/8)).
- [Blacksuite](https://github.com/Blacksuite) discovered that the video decoder's interrupt rate
  shows playing or paused, measured it, and contributed the probe
  ([#3](https://github.com/Mrslimon/samstream/pull/3)) that playback state is built on.
- [CCOSTAN](https://github.com/CCOSTAN) reported, privately and with a proposed fix, that the TV relay addresses did
  not check who was asking and that corner picture addresses stayed valid too long
  ([security advisory](https://github.com/Mrslimon/samstream/security/advisories/GHSA-r7px-j7hw-gq89)). Fixed in 0.4.6.

## Issues closed

Thank you to everyone who reported something. These issues are closed, with what came of each one.

- [#1](https://github.com/Mrslimon/samstream/issues/1) by [ToddAlvord](https://github.com/ToddAlvord): A 2026 S90H shows a 4-digit PIN and setup wanted 8. Setup now takes 4 to 8 digits (0.2.8).
- [#2](https://github.com/Mrslimon/samstream/issues/2) by [ToddAlvord](https://github.com/ToddAlvord): Only show a stream when the TV is already on. Samstream turns the TV on on purpose, so it is answered with a condition in your automation rather than a change.
- [#4](https://github.com/Mrslimon/samstream/issues/4) by [ssander96](https://github.com/ssander96): A live doorbell camera in a small pop-up. This became the corner camera.
- [#5](https://github.com/Mrslimon/samstream/issues/5) by [reitermarkus](https://github.com/reitermarkus): No volume control with a soundbar on the optical output. The TV cannot read that volume, so the slider is hidden there and volume up and down are used (0.3.0).
- [#7](https://github.com/Mrslimon/samstream/issues/7) by [andkaran](https://github.com/andkaran): Camera streams without audio, and the TV app taking 5 to 10 seconds to start. The slow launch is fixed (0.4.3).
- [#10](https://github.com/Mrslimon/samstream/issues/10) by [mattbratt](https://github.com/mattbratt): An image and an icon for `samstream.show_notification` (0.4.4).
- [#13](https://github.com/Mrslimon/samstream/issues/13) by [RedFred69](https://github.com/RedFred69): `play_stream` failed for cameras with an HTTP stream, because an RTSP-only option was added to every source (0.4.5b2).
- [#15](https://github.com/Mrslimon/samstream/issues/15) by [RoninByte](https://github.com/RoninByte): a Eufy doorbell showed a blank corner picture and a black full screen. Full screen works, and the corner works once the TV app can save its pictures (0.4.6b1, TV app 0.16.7).
- [#17](https://github.com/Mrslimon/samstream/issues/17) by [ericrall](https://github.com/ericrall): A per-call `fit` (contain, cover or fill) for square cameras on `play_stream` (0.4.5b5).
- [#18](https://github.com/Mrslimon/samstream/issues/18) by [ericrall](https://github.com/ericrall): A `hud: false` option to show only the camera picture (0.4.5b5).
- [#14](https://github.com/Mrslimon/samstream/issues/14) by [JaronStrypsteen](https://github.com/JaronStrypsteen): adding Samstream to Apps2Samsung. Closed as not planned: the Developer Mode host field holds one address, so installing the TV app still needs it pointed at Home Assistant.


## License

[Apache License 2.0](LICENSE).
