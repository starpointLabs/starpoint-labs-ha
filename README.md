# Starpoint Labs for Home Assistant

A Home Assistant integration for Starpoint Labs products. It talks to each device directly on your local network:
no cloud, no account. Today it supports one product, the **DSP Preamp** (firmware 20.04 or later); more will be
added to this same integration.

Tested with Home Assistant 2026.2.3 and 2026.10.4.

## What's new in 0.4.3

- **USB Recording,** a new sensor for a DSP Preamp whose firmware lets a computer record over USB (20.82 or
  later): what the computer records from the preamp's outputs 1 and 2.
  - **Off:** it does not record.
  - **Recording:** the recording carries what the preamp plays, after all its processing.
  - **Silent:** the computer receives silence, and the attribute **Reason** says why in the preamp's own words, for
    example "standby", "a firmware upload" or "the network player plays at 192000 Hz" (the network player holds
    the output at another rate than the recording's).

  It follows the preamp within about a second, as USB Input Sample Rate does, with no extra reads. A track playing
  on the network player meanwhile is not disturbed.
- With such firmware the preamp has 25 entities once Home Assistant has restarted after the update. If you update
  the preamp's firmware to 20.82 or later afterwards, reload the integration once to get USB Recording (below).
- Nothing else changes: the 24 entities of 0.4.2 keep their names and entity IDs, and with older firmware they
  are all there is.

## What's new in 0.4.2

- **USB Input Sample Rate follows the USB input on its own** with DSP Preamp firmware 20.76 or later, which
  announces changes of its USB input (a computer attaching or leaving, a sound starting or stopping, a new rate):
  the sensor shows them within about a second. It costs at most one short read a second while a computer's
  stream changes, and nothing while it does not. A track playing on the network player meanwhile is not
  disturbed: its position does not jump. With older firmware it stays as in 0.4.1 (below).
- **A command the preamp cannot carry out now says why.** With firmware 20.34 or later, play, pause, stop, next,
  previous or seek on the Network Player fails with the preamp's reason instead of seeming to work: "no Lyrion
  server is connected", "no radio station is on", or "cannot seek in a live stream". Before, nothing happened and
  no error was shown.
- Ready for Home Assistant 2026.12: the integration describes its device in the way Home Assistant now asks
  for, not in the older way 2026.12 deprecates (and 2027.12 removes).
- Nothing else changes: the same 24 entities, with the same names and entity IDs.

## What's new in 0.4.1

- **USB as a source,** for a DSP Preamp whose firmware has USB audio (20.37 or later): the Source select and the
  Network Player's source list offer **S/PDIF, Network and USB**. Choosing USB works with no computer attached and
  in standby, as on the front panel; it changes what plays through your loudspeakers. With older firmware the list
  stays S/PDIF and Network.
- **USB Input Sample Rate**, a sensor beside SPDIF Input Sample Rate: "96 kHz · 24-bit", "Not streaming", "No
  computer". The preamp does not announce changes of its USB input, so this shows what the preamp reported at its
  last change of anything else (a setting, the player, the rate it measures while USB plays), or after your last
  command. A new entity: reload the integration after updating the preamp's firmware to get it.
- **Play and pause do only what they say** with firmware 20.34 or later, which has separate play and pause
  commands: each is sent at once, from any state. Older firmware keeps the guarded play/pause of 0.4.0.
- **A sharper cover** from Lyrion: 300 px, asked of Lyrion, which scales it (was 150 px). Covers from a UPnP
  server come as the server gives them; the radio has none.
- Nothing else changes: the entities of 0.4.0 keep their names and entity IDs.

## New in 0.4.0

- **The network player and the source,** for a DSP Preamp with firmware 20.17 or later (the firmware with Lyrion,
  internet radio and a UPnP renderer). Two new entities:
  - **Network Player** (a media player): what plays (title, artist, album, cover, position), and play, pause,
    stop, next, previous, seek and the source. With the radio, next and previous change the station.
  - **Source** (a select): S/PDIF or Network. It changes what plays through your loudspeakers.
- The media player has **no volume, mute or power controls**, on purpose: the preamp's volume reaches +24 dB with
  a loudspeaker behind it, and a "volume to 100 %" from an automation or a voice assistant must never mean that.
  Use the Master Volume, Mute, Standby and Shutdown entities, as before. It is shown off while the preamp is in
  standby or shut down.
- Not in this version: browsing the library, playing a chosen album or station, the queue.
- With firmware before 20.17 nothing changes: the same 21 entities. After updating the preamp's firmware, reload
  the integration (or restart Home Assistant) to get the two new entities.

## New in 0.3.1

- **Waiting on the preamp is sturdier.** After an unexpected error it falls back to polling and tries again,
  instead of stopping until the entry is reloaded; and a change is never shown over a newer one.
- **Another unit at the same address** (a second preamp with the same name, or a replacement) is no longer read
  or controlled as yours: the entities become unavailable, and a notice under **Repairs** says why.
- **Diagnostics** leave out the codes learned from your remote, and say whether the preamp is waited on or
  polled, and why.

## New in 0.3.0

- **Changes show at once.** A change made on the preamp's own page, its front panel or its remote now shows in
  Home Assistant at once with firmware 20.08 and later. With older firmware it shows within about 3 seconds, as
  before.
- **A notice when the integration needs updating.** If a firmware update gives the preamp an interface this
  version of the integration does not know, its entities become unavailable (as before) and a notice under
  **Settings** > **System** > **Repairs** names the device and says to update the integration.
- **The Starpoint Labs icon and logo** on the integration's pages (Home Assistant 2026.3 and later).

Nothing else changes: the same device, entities, names and entity IDs. Update it in the Marketplace or HACS and
restart Home Assistant when asked.

## Installing

### From the Marketplace (Home Assistant 2026.11 and later)

1. Go to **Settings** > **Marketplace**.
2. In the upper-right corner, select **Add from link**.
3. Under **GitHub link**, enter `https://github.com/starpointLabs/starpoint-labs-ha` and select **Add**. If the
   Marketplace asks for the type, choose **Integration** and select **Add** again.
4. Select **Starpoint Labs** in the list to open its page, then **Install**, check the version, and **Install**.
5. If the Marketplace says a restart is needed, restart Home Assistant (the repair under **Settings** > **System**
   > **Repairs** can do it).

The Marketplace needs a connection to GitHub to add a repository by link, and asks for it when you add one.
Later versions show up under **Settings** > **Updates**.

### With HACS (Home Assistant before 2026.11)

1. Open **HACS**, select the three dots in the upper-right corner, then **Custom repositories**.
2. Enter `https://github.com/starpointLabs/starpoint-labs-ha`, choose the type **Integration**, and select
   **Add**.
3. Find **Starpoint Labs** in HACS, open it, and select **Download** (bottom right), then **Download** in the
   dialog.
4. Restart Home Assistant (**Settings** > **System** > the power button at the top right > **Restart Home
   Assistant**).

### By hand

Copy the folder `custom_components/starpoint_labs` from this repository into your Home Assistant configuration
folder, so that it ends up as `config/custom_components/starpoint_labs` (beside `configuration.yaml`; create
`custom_components` if there is none). Then restart Home Assistant.

Home Assistant writes one warning in its log that `starpoint_labs` is a custom integration it has not tested.
That is expected for every custom integration.

## Setting it up

**Settings** > **Devices & services**. Either a **Discovered** card for the DSP Preamp is there (select **Add**,
then **Submit**), or select **Add integration**, search for **Starpoint Labs**, and enter:

- **Host:** `dsp-preamp.local`, or the preamp's IP address (your router's list of devices shows it). If the name
  does not work on your installation, use the address.
- **Port:** 80.

The integration asks the device what it is, reads its firmware version, and adds it as one device. It refuses a
device it does not support ("update the integration"), and a second entry for the same device.

## The DSP Preamp's entities

All on one device, **DSP Preamp** (manufacturer Starpoint Labs, model DSP Preamp (dsp-preamp), the firmware
version, and a link to the preamp's own page; from firmware 20.06 also its serial number, the device's own ID).
The names are those the preamp's earlier ESPHome firmware (v13.40) gave Home Assistant. A name you give the
device in Home Assistant is kept.

| Entity | Type | What it does |
|---|---|---|
| Master Volume | Number, −80 to +24 dB in 0.5 dB steps | Sets the volume. Setting it also unmutes, as on the preamp. Above the preamp's Max master gain (Settings > AUDIO on its page, 0 dB unless changed) the preamp keeps its maximum and the slider goes back to it |
| Output Group 1 to 4 Trim | Number, −20 to +6 dB | The four output groups' level trims |
| Standby | Switch | On = standby. Shows off while the preamp is shut down |
| Shutdown | Switch | On = shut down (standby, then the DSP held in reset). Off powers the preamp on |
| Mute | Switch | |
| Output Group 1 to 4 Mute | Switch | |
| Preset | Select, A or B | |
| Output Group Mode | Select, Mode 1 to 4 | Recalls a mode of the active preset. Recalling a mode never stored stores the current setup into it (as the preamp's page does). Unknown when no mode is active |
| SPDIF Input Sample Rate | Sensor (text) | As the front panel words it: "48 kHz · 24-bit", "No signal", "Locking..." |
| Output Group Mode Name | Sensor (text) | The active mode's name, "None" when no mode is active |
| Output Group 1 to 4 Name | Sensor (text, diagnostic) | Set the names on the preamp's page |
| SPDIF Locked | Binary sensor | The S/PDIF input is locked to a signal |
| Source | Select, S/PDIF, Network or USB | Firmware 20.17 and later. What the preamp plays: the S/PDIF input, its network player, or (firmware 20.37 and later, which has USB audio) the computer on its USB port. USB can be chosen with no computer attached and in standby, as on the front panel |
| USB Recording | Sensor: Off, Recording or Silent | Firmware 20.82 and later. What a computer records from the preamp over USB: nothing (Off), the preamp's outputs 1 and 2 after all processing (Recording), or silence (Silent), with the preamp's reason in the attribute **Reason** while Silent: "standby", "a firmware upload", "a restart", "the clocks start", "the clocks change to the recording's rate", or "the network player plays at 192000 Hz" when the network player holds the output at another rate than the recording's. A computer that only records leaves USB Input Sample Rate at "Not streaming". Follows the preamp within about a second |
| USB Input Sample Rate | Sensor (text) | Firmware 20.37 and later. As the front panel words it: "96 kHz · 24-bit", "Not streaming", "No computer". With firmware 20.76 and later it follows the USB input within about a second. With 20.37 to 20.75, which do not announce changes of the USB input, it shows the input as of the preamp's last change of anything else, or your last command |
| Network Player | Media player | Firmware 20.17 and later. Off in standby or shut down; else playing, paused, buffering or idle, with title, artist, album, length, position and cover (Home Assistant fetches the cover itself from your music server and shows it through its own image proxy; from Lyrion at 300 px). The attribute **Controlled by** says who plays: Lyrion, UPnP or Internet radio. Play, pause, stop, next, previous, seek (not on the radio) and the source, from the same list as the Source select. Play never pauses and pause never plays: with firmware 20.34 and later each is the preamp's own command; with older firmware, which has one play/pause command, play is sent only when the player is paused or idle and pause only when it plays. A command the preamp cannot carry out now (firmware 20.34 and later: no Lyrion server connected, no radio station on, a seek in a live stream) fails with the preamp's reason. No volume, mute, on or off. While USB or S/PDIF plays it shows the network player as it was left |

**What the entities show** is always what the preamp reports, read back after every command, never what was
asked for. Changes made on the preamp's page, its front panel or its remote appear at once with firmware 20.08
and later, and within about 3 seconds with older firmware.

**When the preamp does not answer** (it restarts after a firmware update, or it is powered off), its entities
become unavailable and come back by themselves when it answers again. Home Assistant's log gets one line when it
goes and one when it is back.

**When the preamp is shut down** it still answers. The Shutdown switch stays usable (switch it off to power the
preamp on). Every other control is refused with "The DSP Preamp is shut down. Switch Shutdown off to power it on
first." The other entities keep showing their values.

**After a firmware update that the integration does not know yet** (the preamp reports a newer version of its
interface), the entities become unavailable and **Settings** > **System** > **Repairs** shows a notice naming the
device: update the integration, then restart Home Assistant. The notice goes by itself once the integration
knows the preamp's interface, or when the device is removed.

**After a firmware update that adds a control,** its entity appears once the integration is reloaded
(**Settings** > **Devices & services** > **Starpoint Labs**, the device's **⋮** menu > **Reload**). Nothing
appears or disappears in between.

## Other Starpoint Labs products

A later Starpoint Labs product that reports its model and interface version works without a new version of the
integration: it gets the controls and readings it reports, under general names ("Volume", "Mute",
"Group 1 Trim", "Input Signal"), on a device shown under the product's own name. A product that needs more than
that, or reports an interface version newer than this integration knows, is refused with a request to update
the integration.

## What it does to the device

**With firmware 20.08 and later** the integration keeps one request open at the preamp. The preamp answers it as
soon as something changes, or after 25 seconds with nothing changed, and the integration sends the next one.
Only when something changed does it read the full state (about 3.5 KB). If waiting does not work for a while
(the preamp is restarting, or already has as many requests open as it takes), the integration polls as below
and goes back to waiting when it can.

**With older firmware** it sends the preamp one small status request every 3 seconds (about 80 bytes back, a
few milliseconds of the preamp's time), and reads the full state only when that status says something changed.

A command is followed by a read of the full state at once. **The network player** (firmware 20.17 and later) has
a short reply of its own (about 300 bytes), read only when the preamp says the player changed (a new track, play,
pause, a seek, and from firmware 20.76 a change of the USB input or, from 20.82, of a recording, at most once a
second): a track playing for an hour costs nothing; Home Assistant counts its position on by itself. The integration has at most two connections to the
preamp at a time: the one waiting, and one for a command or a read. It reads no meters, takes nothing from a web
page open on the preamp, and does not wake the front panel. When Home Assistant stops, or the entry is reloaded
or deleted, it closes its waiting connection.

A command from Home Assistant (a new volume, a mute) is a user's action like any other: it lights the front
panel and can show a short note on it, as a change from the preamp's page does.

## Removing it

1. **Settings** > **Devices & services** > **Starpoint Labs** > the three dots on the entry > **Delete**.
2. Remove the integration itself: in the Marketplace or HACS, open **Starpoint Labs** and remove it from its
   three-dots menu; or, if you copied it by hand, delete `config/custom_components/starpoint_labs`. Then restart
   Home Assistant.

## Moving from the earlier test version (`dsp_preamp`)

An earlier test version of this integration was called **DSP Preamp** (domain `dsp_preamp`, version 0.1.0). The
two are separate integrations; nothing is carried over. Before you install this one:

1. **Settings** > **Devices & services** > **DSP Preamp** > the three dots on the entry > **Delete**.
2. Delete the folder `config/custom_components/dsp_preamp`.
3. Restart Home Assistant, then install and set up Starpoint Labs as above.

The new entities get the same entity IDs as before (`number.dsp_preamp_master_volume` and so on), because the
device is still called "DSP Preamp"; automations and dashboards that used them keep working, and history, which
Home Assistant keeps by entity ID, continues.

## Beside the preamp's earlier ESPHome firmware

If Home Assistant still has an ESPHome device named "DSP Preamp" (the preamp's earlier v13.40 firmware), its
entities already hold IDs such as `number.dsp_preamp_master_volume`, and this integration's entities get the
same IDs with `_2` added. Both show the same names, which is easy to mix up.

- **While both are in use:** rename one device (its device page > the pencil), for example the new one to
  "DSP Preamp REV A".
- **When the ESPHome device is retired:** delete it (**Settings** > **Devices & services** > **ESPHome**), then
  rename this integration's device back to "DSP Preamp" and let Home Assistant rename its entity IDs. They lose
  their `_2`, and automations, scripts and dashboards that used the old IDs work with the new preamp. Check each
  ID afterwards; rename any that kept its `_2` on the entity's settings page.

## Known limits

- Up to firmware 20.05 the DSP Preamp announces itself without a device ID, so two preamps on one network are
  told apart by the address each was added with. From firmware 20.06 each one reports its own ID.
- Two preamps share the name `dsp-preamp.local`, and it can pass from one to the other. With more than one, add
  each from its discovery card or by its IP address. An entry added by the name stops, with a notice, when the
  name leads to the other unit; a command sent in the moment before it notices can reach that unit once.
- No password: the preamp has none.
- Firmware before 20.08 cannot tell the integration about a change, so changes made elsewhere show within the
  3-second poll. Update the firmware to see them at once.

## For developers

Python 3.13. The tests use Home Assistant's test plugin (`pytest-homeassistant-custom-component`, Home
Assistant 2026.2.3; on GitHub also 2026.10.4 with Python 3.14, `requirements_test_2026_10.txt`):

```
python -m venv .venv
.venv/bin/python -m pip install -r requirements_test.txt
.venv/bin/python -m pytest -o pythonpath=.
```

On Windows a few test-only stand-ins are needed; see [tests/README.md](tests/README.md). `tests/fake_preamp.py`
is a fake DSP Preamp for the tests, and runs on its own to try the integration without a preamp
(`python tests/fake_preamp.py --host 0.0.0.0 --port 8080`).

How the integration is built for more than one product (each function defined once, a product's entry as
data, the device interface), how a product is added, the functions set down for later, and the DSP Preamp's
interface entity by entity: [docs/interface.md](docs/interface.md).

## Licence

MIT, see [LICENSE](LICENSE).
