# The preamp's HTTP interface, as the integration uses it

Written 2026-12-09 for integration 0.1.0, updated for 0.2.0, 0.3.0, 0.4.0, 0.4.1, 0.4.2 and 0.4.3. What the DSP
Preamp's firmware does on its `/dsp/` interface (20.04 to 21.07), and what each entity was under the preamp's earlier
ESPHome firmware (v13.40), whose names and behaviour the integration keeps. The source and the network player
(section 10) are new in 0.4.0, USB as a source and plain play and pause in 0.4.1, USB Recording in 0.4.3: v13.40
had no such entities.

Real replies recorded from board 1, read only, are in `tests/recorded/20.04/`, `tests/recorded/20.08/`,
`tests/recorded/20.27/`, `tests/recorded/20.71/`, `tests/recorded/20.81/` and `tests/recorded/21.07/`.

## 0. The requests

| Request | Reply |
|---|---|
| `GET /dsp/state` | The whole state of the active preset, JSON, about 3.7 KB on board 1 (up to about 7 KB with every part built). Keys on 20.08: `r rs a mv mu xm dm sb sd nr model product api fr fv fb id dl g gm n vw og md so fp ir clip mg mf src cp cps lim c x w ws`. Added since 20.04: `model`, `product`, `api` (20.06), `fp`, `ir` (the front panel's and the remote's settings), `w`, `ws` (20.08) |
| `GET /dsp/poll/<page>` | Status and the meters of one page of the web page. With page 9 on 20.08: `{"r":…,"nr":0,"rs":0,"sb":0,"sd":0,"k":0,"s":"No signal","m":[],"pi":50,"w":"5e1f0a03-1"}` (97 bytes; 80 before 20.08, without `w`) |
| `GET /dsp/set/<commands>` | `{"r":<revision>}`, or an error (section 5) |
| `GET /dsp/wait/<tag>` | From 20.08: held until the status changes or 25 s pass, then the page-9 status with `"wa"` (section 9). Older firmware: 404 |
| `GET /dsp/np` | From 20.17: `{"nr":…,"src":{…}}`, the source and the network player alone, about 300 bytes (section 10). Older firmware: 404 |

Commands are `key:value` pairs separated by commas. The path is percent-decoded once and `+` becomes a space,
so a value never needs encoding for the keys the integration sends (digits, `-`, `.`).

**`r`** is the preamp's revision counter, a 32-bit number that starts anywhere at each start of the firmware
and is bumped on every settings change from any side (page, front panel, remote, a command), and by the power
and DSP-reset transitions. Only equality means anything.

**`w`** (20.08 on) is the status's tag, a short text that changes whenever a key of the page-9 status changes
(section 9). It is compared whole, never read apart. `ws` is the longest time a held request is held, in seconds
(25).

## 1. The 21 entities

Names and ranges from v13.40; values and commands from the firmware today. "v13.40 did" is what v13.40 sent
and showed.

| # | Entity (platform) | Value: where, type | Command today | v13.40 did |
|---|---|---|---|---|
| 1 | Master Volume (number, slider, −80 to +24 dB, step 0.5, `mdi:volume-high`) | state `mv`, float dB, one decimal | `master:<dB>`: clamped to −80 and the max master gain `mg` (0, 6, 12, 18 or 24, in the state), rounded to 0.1 dB, **and unmutes** | `master:%.2f`. Same effect. Above `mg` the preamp snaps back (as v13.40) |
| 2–5 | Output Group 1 to 4 Trim (number, slider, −20 to +6 dB, step 0.5, `mdi:tune-vertical`) | state `og.t[n-1]`, float dB | `o<n>.t:<dB>`: clamped −20 to +6, rounded to 0.1, a note on the front panel | `o%d.t:%.1f` |
| 6 | Standby (switch, `mdi:power-standby`) | `sb` and `sd` in poll or state: on = `sb == 1 and sd == 0` | `standby:1` / `standby:0` (a request the preamp carries out a moment later: `sb` follows) | The same. Shown as standby and not shut down |
| 7 | Shutdown (switch, `mdi:power`) | `sd` in poll or state | `shutdown:1`; `shutdown:0` is the one command a shut-down preamp takes | The same |
| 8 | Mute (switch, `mdi:volume-off`) | state `mu`, 0/1 | `mute:1` / `mute:0` | The same |
| 9–12 | Output Group 1 to 4 Mute (switch, `mdi:speaker-off`) | state `og.m[n-1]`, 0/1 | `o<n>.m:1` / `o<n>.m:0` (2 would toggle); a note on the front panel | `o%d.m:%d` |
| 13 | Preset (select A, B, `mdi:alpha-a-box-outline`) | state `a`, 0 = A, 1 = B | `preset:0` / `preset:1`: soft mute around the switch, solo cleared, a master above 0 dB comes back to 0 dB, a note on the front panel | The same |
| 14 | Output Group Mode (select Mode 1 to 4, `mdi:playlist-music`) | state `md.a`: 0 to 3, or −1 = none active | `md.r:<1-4>`. Recalling a mode **that was never stored stores the current setup into it** and makes it active, as v13.40 | `md.r:%d`. With no active mode v13.40 left the select as it was; the integration shows it as unknown (the preamp's truth) |
| 15 | SPDIF Input Sample Rate (text sensor, `mdi:waveform`) | poll `s`, text: `No signal`, `Locking...`, `48 kHz`, `48 kHz · 24-bit`, `… · AC3`, `47.3 kHz (?)`, `DSP not responding`. **Not in the state** | none | The same text |
| 16 | Output Group Mode Name (text sensor, `mdi:label-outline`) | state `md.n[md.a]`, or `None` when `md.a` is −1 | none | The same, `None` included |
| 17–20 | Output Group 1 to 4 Name (text sensor, diagnostic, `mdi:label-outline`) | state `og.n[n-1]`, text | none (the page sets them with `o<n>.n:<hex>`) | The same |
| 21 | SPDIF Locked (binary sensor) | poll `k`, 0/1: the S/PDIF receiver's lock. **Not in the state** | none | The same |

No v13.40 entity did more than its one command: none of them woke the preamp from standby first. A volume or
mute change in standby is taken and applies when the preamp wakes, as under v13.40. The integration goes
through `/dsp/set/`, which applies the commands as v13.40's entities did and does nothing else.

Not offered, as decided: DSP Reset, Reload DSP Program, DSP I2C Polling.

### The functions behind them

The integration knows sixteen **functions**, each defined once with no product in it
(`custom_components/starpoint_labs/functions.py`); the 21 entities are the first twelve as the DSP Preamp shows
them, and `source`, `player` (0.4.0), `usb_format` (0.4.1) and `usb_recording` (0.4.3) are the four of section 10.
A function's defaults (keys, command, range, step, unit, icon, category) are the DSP Preamp's, from the table
above; only the default shown names are generic. The DSP Preamp's registry entry changes nothing but the names.

| Function | Entity type | Default name | The DSP Preamp's name | Read from (dsp-http) | Command (dsp-http) | Unique ID ends |
|---|---|---|---|---|---|---|
| `volume` | number | Volume | Master Volume | state `mv` | `master:<dB>` | `_volume` |
| `mute` | switch | Mute | Mute | state `mu` | `mute:<0/1>` | `_mute` |
| `standby` | switch | Standby | Standby | status `sb` (shown: `sb` and not `sd`) | `standby:<0/1>` | `_standby` |
| `shutdown` | switch | Shutdown | Shutdown | status `sd` | `shutdown:<0/1>` | `_shutdown` |
| `preset` | select (A, B) | Preset | Preset | state `a` | `preset:<0/1>` | `_preset` |
| `group_trim`, per group | number | Group {n} Trim | Output Group {n} Trim | state `og.t` (a list) | `o<n>.t:<dB>` | `_group_trim_<n>` |
| `group_mute`, per group | switch | Group {n} Mute | Output Group {n} Mute | state `og.m` (a list) | `o<n>.m:<0/1>` | `_group_mute_<n>` |
| `group_name`, per group | sensor, diagnostic | Group {n} Name | Output Group {n} Name | state `og.n` (a list) | none | `_group_name_<n>` |
| `mode` | select (Mode 1 to the list's length) | Mode | Output Group Mode | state `md.a`; options: `md.n` | `md.r:<1-n>` | `_mode` |
| `mode_name` | sensor | Mode Name | Output Group Mode Name | state `md.n[md.a]`, `None` when none | none | `_mode_name` |
| `input_signal` | binary sensor | Input Signal | SPDIF Locked | status `k` | none | `_input_signal` |
| `input_format` | sensor | Input Format | SPDIF Input Sample Rate | status `s` | none | `_input_format` |
| `source` | select (the model's source list, of which the device may offer only some) | Source | Source | state `src.s`, only with `src.p` (section 10) | `src:<0/1/3>` | `_source` |
| `player` | media player | Player | Network Player | state `src.p`, then `/dsp/np` when `nr` moves (section 10) | `np:6` and `np:7` where `src.p.pp` is 1, else `np:1`; `np:2`, `np:3`, `np:5`, `seek:<s>` | `_player` |
| `usb_format` | sensor | USB Format | USB Input Sample Rate | state `src.u.n`, and `/dsp/np` (section 10) | none | `_usb_format` |
| `usb_recording` | sensor with fixed states: Off, Recording, Silent; attribute Reason | USB Recording | USB Recording | state `src.u.i` (0, 1, 2) and `src.u.iw`, and `/dsp/np` (section 10) | none | `_usb_recording` |

- **Which a device gets:** a function's entity exists when the first state and status of a set-up carry its
  key; a numbered function once per item of its list (four groups on the DSP Preamp today); `mode` only when
  `md.n` lists modes; `source` only when the model gives a source list. Decided at each set-up of the entry: a
  firmware update that adds a key shows after the integration is reloaded. The DSP Preamp on 20.04 to 20.16 gets
  exactly the 21; from 20.17 (the network player) also `source` and `player`, 23 in all; from 20.37 (USB) also
  `usb_format`, 24; from 20.82 (recording over USB) also `usb_recording`, 25. A select's options are the
  exception: which of them the device offers follows each reply (section 10, USB).
- **Unique IDs** (from 0.2.0, never to change): `<entry id>_<function>`, `<entry id>_<function>_<n>` for a
  numbered one. The shown names decide the entity IDs Home Assistant makes: `number.dsp_preamp_master_volume`,
  as 0.1.0 made them.
- **Behaviour that belongs to a function** stays with it, for every product: Standby shown as standby and not
  shut down; standby and shutdown read again until they show (the device carries them out a moment later);
  `shutdown:0` the one command a shut-down device takes.

## 2. What each request sets off

### `/dsp/poll/<page>`

- **Pages 0 to 8 are the web page's:** asking for one makes the preamp read the DSP's meters for that page for
  a while, and hands over the meter peaks, the compressor and limiter readings and the clip bits for it, so a
  second reader would steal them from an open web page.
- **Any other page (the integration uses 9) does none of that:** no meters read or taken (`"m":[]`), no clip
  bits, no client marks. From 20.06 it also leaves the page's own timing alone: only a poll of pages 0 to 8
  clears the meter peaks when the page has not asked for a second. (On 20.05 and older a page-9 poll could clear
  them, which mattered only to a page whose tab came back within 1 s of it.)
- It does **not** bump `r`, so it does not wake the front panel and puts no note on it.
- The reply is the status part only: `r`, `nr`, `rs`, `sb`, `sd`, `k`, `s`, then `m` (empty) and `pi`, and from
  20.08 `w`. Two keys appear at its start only while they apply: `"ld":1` while the DSP program loads (`2`: the
  load failed), `"fwu":1` while a firmware upload is announced. Measured on board 1: 2 to 20 ms per request.

**So the cheap request with no effect is `GET /dsp/poll/9`.** It carries everything that changes without
bumping `r`: `s` and `k` (the S/PDIF status, read by the preamp once a second without a revision change), and
`sb`, `sd`, `rs`.

### `/dsp/wait/<tag>` (20.08 on)

Changes nothing and sets nothing off: the preamp compares the tag and holds the request, or answers it at once.
Section 9 has the whole behaviour.

### `/dsp/state`

Builds the JSON and changes nothing. Cost: about 3.7 KB, during which the preamp's main loop waits; measured
6 ms on 20.04, up to 25 ms on 20.08 with two requests held. Asked for only when `r` changed. From 20.08 the tag `w` in it is taken before the
state is built, so a change made while it is built makes the next held request answer at once.

### `/dsp/set/…`

Any accepted change bumps `r`. On the front panel (from 20.05) that redraws the screen and, with "wake on app"
on, lights it; the group trim and mute, preset and mode commands also put a note on it. v13.40 did the
same for Home Assistant's changes. This is a user's action, so it is expected; the integration sends a command
only when a user or an automation asks for one.

## 3. Names

- **To the preamp:** output, group and mode names go as hex of their bytes (`o<n>.n:<hex>`, `md<n>.n:<hex>`).
  The preamp keeps only bytes 0x20 to 0x7E, drops leading spaces, trims trailing ones, keeps at most 10
  characters for a group and 8 for a mode, and puts `GROUP n` / `MODE n` in place of an empty name. The web
  page sends the same. The integration sends no names; `encode_name()` in `protocols/dsp_http.py` is there for
  later.
- **From the preamp:** JSON text: `"` and `\` escaped, bytes below 0x20 dropped. So a name is printable ASCII
  and arrives unchanged.

## 4. Telling preamps apart

- **The device ID:** `id` in the state, the unit's Ethernet MAC as 12 hex digits in capitals (`0200005E0001`
  in the recording), in every build from firmware 20.06. Firmware 20.05 and older report it **empty**.
- **The state names the device** from 20.06: `"model":"dsp-preamp"`, `"product":"DSP Preamp"`, `"api":1`, beside
  `fr`. Before 20.06 none of the three is there.
- **mDNS** (seen on 20.08): host name `dsp-preamp.local`, instance name `DSP Preamp`, two services on port 80,
  `_starpoint-labs._tcp` and `_http._tcp`, **both with the same six TXT records**:

  | Record | Value |
  |---|---|
  | `model` | `dsp-preamp` |
  | `product` | `DSP Preamp` |
  | `id` | the device ID, as in the state |
  | `fr` | the firmware version (`20.08`) |
  | `proto` | `dsp-http` |
  | `api` | `1` |

  Firmware 20.05 and older announce only `_http._tcp`, with no TXT records.

**What the integration uses:** the device ID when the device has one; until then (20.05 and older), the host name
or address as entered (or as discovered), lowercased. A second entry is refused when its unique ID matches, and
also when its host resolves to the same address as an existing entry's. An entry set up before the firmware
reported a device ID takes it as its unique ID once it does. Discovery listens on both services; with an `id`
record a preamp is known before it is asked anything, and an entry set up by address follows the device to a new
address. From the announcement alone the integration refuses a `proto` it does not have, an `api` newer than it
knows and an unknown `model` without `api` (section 7).

### Two units with one name

Every unit starts with the same host name and instance name. The preamp's mDNS settles a clash itself:

- **The host name.** When two units claim `dsp-preamp.local`, the one with the **higher IPv4 address keeps it**,
  whichever started first; the other renames itself `dsp-preamp-2.local` (then `-3`, and so on) and announces
  that.
- **The services.** The instance name is renamed the same way: `DSP Preamp-2`.
- **Only mDNS changes.** The unit's own displays and its DHCP host name still say `dsp-preamp`.

**What the integration does about it today:**

- **Discovered units** are each known by the `id` record, set up by address, and followed to a new address: two
  units are two cards and two entries, whatever their names.
- **An entry added by hand with the name `dsp-preamp.local`** follows the name, not the device. If a second unit
  with a higher address joins, the name passes to it. With more than one unit, add each from its discovery card
  or by its address, not by the shared name.
- **Another unit at an entry's address** (0.3.1 on). Once an entry has a device ID (its unique ID, from firmware
  20.06), a unit whose state reports another ID is not the entry's device: what it says is not taken in, nothing
  is sent to it (a command fails with "another unit answers"), the entities are unavailable, and a notice in
  Repairs names the last four characters of both IDs. The notice goes when the entry's unit answers again, and
  with the entry. An entry made before the firmware reported IDs (its unique ID is the host) is not checked, and
  takes the ID at its next set-up, as before.
- **When it is noticed.** The ID is in `/dsp/state`, which is read anyway: at set-up, after the device was away,
  and whenever `r` differs from the last state seen; the check costs no request. A unit unplugged and another
  plugged in is away for a moment, so the next answer is read whole. The name passing to another unit while both
  run is noticed at the first status from it (its `r` is not the last one seen): at the next poll, or with push
  when the wait held on the first unit ends (25 s at most). A command sent in that gap reaches the other unit
  once; its own read then finds the other ID. While the other unit answers, its state is read again only when
  its `r` changes.
- **Discovery** offers a unit with another `id` as a new device, even when an entry added by name now leads to
  its address; the entry is left as it is.

## 5. What the preamp answers, by state

| State | `/dsp/state`, `/dsp/poll/9` | `/dsp/set/…` | `/dsp/wait/<tag>` (20.08 on) |
|---|---|---|---|
| Restarting (firmware update, crash, power) | No connection: refused or timed out, for a few seconds (2.4 to 2.5 s measured for a planned restart) | the same | the same. A request held when a planned restart begins is answered first with `"wa":4` (section 9) |
| A firmware upload under way (announced with `"fwu":1`) | The server takes nothing else until the upload ends (about 20 s): requests wait or time out | the same | Held requests answer `"wa":1` with `"fwu":1` when it is announced, `"wa":4` before the restart |
| Core not started (manual run mode, or early in start-up) | **503** `{"err":"core not started"}` | 503, the same | 503, the same; nothing is held |
| DSP in reset or loading (`rs:1`, `ld:1`) | Answers; values are the stored settings | Taken (stored, written to the DSP after its restore) | Held as usual |
| Standby (`sb:1, sd:0`) | Answers | Taken, all keys (master, mute, groups, preset, mode, `standby:0`) | Held as usual |
| Shut down (`sb:1, sd:1`; `rs:1` once the DSP is held in reset) | Answers. `s` and `k` keep their last values: the status read stops while the DSP is in reset | **409** `{"err":"shutdown"}` for everything except `shutdown:0` | Held as usual |
| A bad key or value | | **400** `{"err":"bad"}` | |
| Unknown path | **404** `{"err":"not found"}` | | 404 on 20.07 and older |
| Service lock (keys behind the service password; the integration sends none) | | **403** `{"err":"svc"}` / **429** `{"err":"svcwait"}` (20.05 and older send both with the status line `500 Internal Server Error`) | |
| No memory for a reply | | | **500** `{"err":"no memory"}` |

Replies are sent in one piece with `Content-Length`, `Cache-Control: no-store`; the connection stays open
(HTTP/1.1). The server answers **one request at a time, except the requests it holds** (`/dsp/wait`, at most
two in all, for every client together). It has 7 connections for everyone; when it needs one it closes the least
recently used idle connection, not a held one. It logs any `/dsp/` request that takes 300 ms or more.

## 6. What the firmware added for the integration, and what is still open

Built:

1. **Page 9 as a status-only poll** (20.06): it sets nothing off (section 2).
2. **A device ID in every build** (20.06): `id`, the Ethernet MAC.
3. **mDNS with TXT records** (20.06): the device ID, the model, the product, the firmware version, the protocol
   and the interface version, on `_starpoint-labs._tcp` and `_http._tcp` (section 4).
4. **`model`, `product`, `api`** in the state (20.06).
5. **The real status lines for the service lock**, 403 and 429 (20.06).
6. **Push** (20.08): the held request of section 9, which the integration waits on from 0.3.0.

Still open:

1. **A host name that differs between units.** Today the mDNS settles a clash by renaming one unit (section 4).
2. **A password:** when the interface gets one, how it is sent; the integration has one place for it.

## 7. Adding a product

The integration (0.2.0 on) is one integration, domain `starpoint_labs`, for every Starpoint Labs product. A
function is defined once, generically (section 1, `functions.py`); a product's entry in the model registry
(`models.py`) is data; a protocol is a module in `protocols/`. **The domain and the unique-ID rule of 0.2.0
never change.**

**What the firmware must report,** so the integration knows what it talks to: its model (`model`, fixed,
lowercase, `dsp-preamp`), the version of its interface (`api`, changed only when a key or command is removed or
changes meaning; adding a key does not change it), its product name (`product`, `DSP Preamp`), a device ID that
never changes (`id`, the Ethernet MAC) and its firmware version (`fr`), in the state and in the TXT records of
`_starpoint-labs._tcp` (with `proto` naming the protocol).

**How a product is added: three cases.**

1. **A product on the default keys needs nothing.** It reports `model` and `api` (not newer than the newest the
   integration knows for its protocol: 1 for dsp-http) through a protocol the integration has, and is taken
   without a registry entry: it gets every function its replies carry, under the default names ("Volume",
   "Group 1 Trim"), and is shown under its own `product` name (else its `model`).
2. **Its own names, keys or ranges need a data entry** in `MODELS` (`models.py`): the display name; per
   function, only the fields `name` (a key of `strings.json`, which must have the text), `min`, `max`, `step`,
   `unit` and `category`; and the protocol with the keys that differ (`DspHttp({"volume": Key("vol",
   command="vol:{value:.1f}")})`). No entity class, no code. The DSP Preamp's entry is its v13.40 names and
   nothing else; `tests/second_model.py` (a made-up "Test Speaker", for the tests only) has other keys, other
   commands and another range. The range comes from the entry, never from the device. An ID of section 8, or
   one that is no function, is refused.
3. **A new function or a new protocol needs code.** A function: an entry in `FUNCTIONS` with its defaults,
   its default keys in the protocol, its text in `strings.json` and `translations/en.json`, its icon in
   `icons.json`. A protocol: a module in `protocols/` that implements the device interface (`device.py`:
   identify, the cheap status, the full state with a revision, commands, the named errors; and, if the device can,
waiting for a change, which makes the integration wait in place of polling) and a line in
   `PROTOCOLS`. A function of section 8 keeps the ID and meaning set down there.

**Refused, with "update the integration":** an `api` newer than the integration knows, for a known model too,
in the config flow and at the set-up of an existing entry; an unknown model that reports no `api`; in
discovery, a `proto` the integration does not have. A device with no `model` that answers with the DSP
Preamp's keys (`og`, `md`, `mv`, `fr`) is a DSP Preamp (firmware before 20.06, which reports no `model`);
anything else is not a Starpoint Labs device. A newer `api` seen while an entry runs (a firmware update under it) makes its
entities unavailable and puts a notice in Repairs (0.3.0 on) that names the device and says to update the
integration; the notice goes once the integration knows that `api`, or when the entry is removed.

**The device in Home Assistant:**

| Shown | Comes from |
|---|---|
| The device's name and its model | The `product` the device reports; without one, the registry's display name; without that, the `model` as reported |
| The model ID | The `model` the device reports, or the registry's for a DSP Preamp that reports none |
| The serial number | The device ID, when the device has one; left out while it is empty |
| The hardware version | Nothing: no device reports one |

The entry's title and the discovery dialog show the same name. A name the user gave the device is never
overwritten. The device ID stays out of the diagnostics download (it is redacted with the host and `lic`).

## 8. Functions set down for later

Set down by the owner on 2026-12-09 so that their IDs never have to change. `source` (a select: the input or
source that plays) was on this list; from 0.4.0 it is a function (sections 1 and 10), with that meaning.
`media_player` stays set down with its meaning (one entity with volume, mute, source and standby as well); the
network player of 0.4.0 has no volume, mute or standby, so it is a function of its own, `player` (section 10). **Names and meanings only:** no
entity class, no text, no key and no command for any of them until a firmware reports one; each then becomes a
change of its own. The registry and the protocol refuse these IDs for any other use (`RESERVED` in
`functions.py`). Meters are not on the list and are not to be added: one reading every 3 s is useless, and
reading faster competes with the device's own page.

| Function | Entity type | Meaning |
|---|---|---|
| `output_level`, per output | number | One output's level, dB |
| `output_mute`, per output | switch | One output muted |
| `volume_limit` | number | The highest volume the device allows, dB |
| `startup_volume` | number | The volume after power-on, dB |
| `bass`, `treble` | number | Tone controls, dB |
| `balance` | number | Left / right balance |
| `subwoofer_level` | number | The subwoofer's level, dB |
| `sound_mode` | select | A named sound setting (night, loudness and the like) |
| `limiter`, `compressor` | switch | The limiter, the compressor in use |
| `clipping` | binary sensor | A signal clipped since it was last read |
| `temperature` | sensor | The device's or amplifier's temperature |
| `fault` | binary sensor | A protection has tripped (over-temperature, DC, short) |
| `firmware_version` | sensor | The installed firmware's version |
| `wifi_signal` | sensor | Wi-Fi signal strength |
| `auto_standby` | switch | Standby by itself when there is no signal |
| `auto_standby_delay` | number | How long without signal before that |
| `display_brightness` | number | The display's brightness |
| `display_accent` | select | The display's accent colour |
| `status_light` | switch | The device's indicator light |
| `panel_lock` | switch | The front panel's controls locked |
| `remote_control` | switch | The infrared remote accepted |
| `identify` | button | Flash a light to show which unit this is |
| `restart` | button | Restart the device |
| `channel_role` | select | Left, right or mono |
| `trigger_output` | switch | The trigger output |
| `media_player` | media player | One entity for the device: volume, mute, source and standby from the functions above, with play, pause, next, previous and what is playing |
| `firmware_update` | update | The installed version, and installing a newer one |

## 9. Push: the held request (firmware 20.08 on)

`GET /dsp/wait/<tag>` asks the preamp to answer when its status is no longer the one the tag names. It changes
nothing in the preamp.

### Whether the device has it

- `/dsp/state` has `"ws":25` (the longest hold, in seconds) and `"w":"<tag>"`. **No `ws`: no held requests**;
  poll as before.
- `/dsp/poll/9` has `"w"` too.
- `api` stays 1: only keys were added.
- Firmware 20.07 and older answer `/dsp/wait/...` with **404** `{"err":"not found"}`.

### The tag

- A text of up to 31 characters (today a start code and a count, `"5e1f0a03-1"`). **Compared whole, never read
  apart.**
- It changes when any of these keys of the page-9 status changes: `r` (any setting, from anywhere), `nr` (the
  network player's counter), `rs` (DSP in reset), `sb` (standby), `sd` (shut down), `k` (the input's lock), `s`
  (the input's status text), and `ld` and `fwu` when present. The meters (`m`) and the page's poll interval
  (`pi`) are left out.
- It never survives a restart of the firmware: a tag from before a restart is never the present one.
- `/dsp/poll/9`, `/dsp/state` and `/dsp/wait` give the same tag for the same moment.

### The request

`GET /dsp/wait/<tag>`, with the `w` from `/dsp/poll/9`, `/dsp/state` or the last `/dsp/wait` reply. Anything from
`?` or `#` on is ignored. The answer comes:

- **at once**, when the tag is not the present one (also when it is missing, empty or longer than 31
  characters);
- **as soon as the status changes**, when it is the present one;
- **after 25 s**, when nothing changed.

### The reply

`HTTP/1.1 200 OK` with `Content-Type: application/json`, `Content-Length` and `Cache-Control: no-store`. The
connection stays open, except after `"wa":4`, which adds `Connection: close`. The body is exactly the page-9
status at that moment, with `"wa"` as its last key:

```
{"r":699656540,"nr":0,"rs":0,"sb":0,"sd":0,"k":0,"s":"No signal","m":[],"pi":50,"w":"5e1f0a03-5","wa":2}
```

| `wa` | How the answer came | What a client does |
|---|---|---|
| 0 | At once: the tag sent was not the present one | Read what it needs (`/dsp/state` when `r` differs from the last it saw), then wait with the new `w` |
| 1 | The status changed while held | The same as 0 |
| 2 | 25 s passed and nothing changed (the same `w`) | Wait again with the same `w` |
| 3 | Not held: two are held already, by any clients | Poll `/dsp/poll/9` for a while, then try to wait again |
| 4 | The preamp is about to restart (an update, a planned restart, a stuck main loop) | **Close the connection itself:** the preamp restarts about 0.1 s later and sends no close. It is away for a few seconds, then answers 503 until it has started, then any old tag is answered at once |

Errors: **503** `{"err":"core not started"}` (nothing is held; poll slowly and try again); **500**
`{"err":"no memory"}` (try again later).

### Timing and limits

- **Held for 25 s** at most (`ws`); measured 25.02 to 25.03 s. A client's own time limit should be above it, by
  10 s or more.
- **Two held at once,** for every client together. One more is answered at once with `wa` 3, never refused or
  queued. The preamp's own web page does not hold one: it polls.
- **After a change:** a command through `/dsp/set/` reaches the held requests right after that request (5 to
  24 ms measured); any other change (the knob, the remote, standby from the panel, the input's status) after the
  preamp's next pass, 12 to 85 ms measured.
- **The connection** may be used for the next `/dsp/wait`. The server has 7 connections for everyone: two held
  leave five for the page, Home Assistant's other requests and the rest.
- **A client that goes away without closing** keeps one of the two places until its request's 25 s are up. A
  client must close its waiting connection when it no longer wants the answer.

### Every ending, as a held request sees it

| Event | What a held request sees |
|---|---|
| Any setting changed, standby, wake, shut down, power on | `wa` 1, with the new status. Standby and shut down keep the web server running, so waiting goes on there |
| A firmware upload announced by the page | `wa` 1 with `"fwu":1` |
| The upload's restart, a planned restart, a stuck-loop restart | `wa` 4 with `Connection: close`, sent before the network goes down; then no connection for some seconds, then 503 until the device has started, then any old tag is answered at once |
| A power cut, a crash, the network lost | The connection ends or times out with no reply. On reconnecting, an old tag is answered at once if the device restarted |
| Too many connections | Nothing: idle connections are closed, not a held one |
| Core not started | 503 at once; nothing is held |

### What the integration does with it (0.3.0 on)

1. **At set-up**, the first status and state as before. When the state has `ws` and the status a `w`, the
   integration waits: `GET /dsp/wait/<w>`, on a connection of its own that it closes after each answer
   (`Connection: close` in the request). The 3 s poll stops while a wait is out.
2. **Each answer** (`wa` 0, 1, 2) is shown at once: the status keys (`sb`, `sd`, `k`, `s`, `rs`) from the reply
   itself; the state is read only when the reply's `r` is not the last one seen. Then it waits again with the
   reply's `w`. Nothing else is asked while nothing changes: one request every 25 s.
3. **Its own time limit** is `ws` + 10 s (35 s): the device's "nothing changed" always comes first, and a
   device that stopped answering shows within that time.
4. **Every other ending** falls back to the 3 s poll:

   | Ending | What the integration does |
   |---|---|
   | `wa` 3 (no room) | Polls for 30 s (longer than one hold, so another client's wait has been answered once by then), then waits again |
   | `wa` 4 (restarting) | The connection is closed with the answer; polls (the entities go unavailable while the device is away and come back by themselves); the state is read again when it is back, then it waits again with the new tag |
   | 404 (from a device whose state has `ws`) | Polls for 60 s, then asks again (0.3.1 on; 0.3.0 asked again only after the device had been away). A device whose state has no `ws` is never asked |
   | 503, 500 | Polls for 10 s, then waits again |
   | The connection ends, or 35 s with no answer | Polls at once (the poll decides whether the device is there), for 10 s, then waits again |
   | A reply that is not a wait's (no `wa` or no `w`; or answered at once with the very tag sent) | Polls for 10 s, then waits again |
   | An error nobody expected (a fault in the integration, not an answer of the device's) | Logged with its traceback the first time its kind is seen, counted; polls for 10 s, doubled with each one in a row up to 5 min, then waits again. The waiting task never ends by an error; should it end all the same, the poll is switched on |

5. **A command** reads the state itself, as before. Reads take turns (a command's, a poll's, a wait's), and a
   wait's reply is never shown over data read after the wait was sent: a reply that had to wait while a command
   read the device is dropped, nothing is read for it, and the next wait goes out with the present tag (the
   device answers at once if anything still differs). So the entities never step back to an older status, and
   one change is read once.
6. **Unloading, reloading, Home Assistant stopping:** the waiting connection is closed at once, so the device's
   place for it is free again; a reload waits again on a new connection. Never two waits for one device.
7. **Connections at the worst moment: two** (the held wait, and one state read or command). The device has seven
   for everyone.
8. **Diagnostics**, under `push`: whether the device is waited on or polled now, since when, why it is polled
   (`no_push_offered`, `not_found`, `no_room`, `device_busy`, `device_away`, `bad_reply`, `unexpected_error`,
   `another_unit`, `newer_interface`, `task_ended`, or `not_started` before the first wait), how each wait ended
   by count (with `unexpected`), the replies dropped, and the kind (class name) of the last error nobody
   expected. Nothing private: no address, no ID, no error text. The learned remote codes (`ir.k`) are given as
   their number only.

## 10. The source and the network player (firmware 20.17 on; integration 0.4.0)

From firmware 20.17 the DSP Preamp has a network player: Lyrion, internet radio, a UPnP renderer. From 20.37 it is
also a USB audio device, and USB is a third source; from 20.82 a computer can also record the preamp's outputs 1
and 2 over USB. 20.27, 20.71, 20.81 and 21.07 were read on board 1 for this section; the behaviour is from the
firmware's source. v13.40 had no source or media player entity, so there is nothing of
v13.40's to match.

| Firmware | What this section's keys and commands add |
|---|---|
| 20.17 | `src.p` (the player), `nr`, `/dsp/np`; `src:0`, `src:1`, `np:1`, `np:2`, `np:3`, `np:5`, `seek` |
| 20.28 | `np:6` (play) and `np:7` (pause), which do only what they say; not yet announced in the state |
| 20.34 | `src.p.pp`, which says `np:6` and `np:7` are there. A transport command that cannot be carried out now is dropped, and the `np` / `seek` answer says so (`ok`, `why`) |
| 20.37 | USB: `src.s` 3, `src:3`, `src:2` stepping through three sources, the USB part `src.u` (20.35 and 20.36 have the USB device but report none of it) |
| 20.72 | `src.usbfs`, a service setting of the USB input (below) |
| 20.76 | **A change of the USB part raises `nr`,** at most once a second (below) |
| 20.82 | **Recording over USB:** `src.u.i` (what the computer records) and `src.u.iw` (why it receives silence), announced as the rest of the USB part. Nothing in `/dsp/state` or `/dsp/np` changed after it up to 21.07 |

### Where they are

`src` in `/dsp/state` (and in `/dsp/np`):

```
"src":{"s":1,"tone":0,"n":"44.1 kHz","p":{"c":"lms","ly":1,"dl":1,"ra":1,"ri":-1,"rv":1,"rm":"","pm":"","rw":"",
"st":"Idle","sv":"192.0.2.145","f":"FLAC 44.1/16","t":"When Love Comes To Town","ar":"B.B. King",
"al":"Live At The Apollo","cv":"47a4c547","au":"","hp":9000,"d":292.9,"e":170.2,"v":1,"lp":0}}
```

| Key | Type | What it is; what the integration does with it |
|---|---|---|
| `src.s` | 0, 1, 3 | The source the DSP plays: 0 S/PDIF, 1 the network player, 3 USB (20.37 on). 2 is never reported (it is the step command, below). **The `source` select** |
| `src.tone` | number | The test tone's rate, 0 off. −1 means no player output (20.16 and older, which have `src.s` and `n` but no player). Not used |
| `src.n` | text | The rate of the stream the preamp sends its DSP, as the DSP measures it (`No stream`, `44.1 kHz`): the network player's, and USB's while USB is the source (both reach the DSP on the same input). Its clock runs on between streams, so it keeps the last rate (`192 kHz` with USB chosen and nothing streaming). Not used |
| `src.usbfs` | 0, 1 | 20.72 on: a setting of the USB input, on (1) unless turned off: it removes the click Windows' USB audio makes at the start of a sound after a pause. A **service setting**: changed only on the preamp's own page with the service password (`usbfs:1` / `usbfs:0` without it: 403 `{"err":"svc"}`). Always in `src` when `src` is there, before `u`. Not used: no entity |
| `src.u` | object | The USB audio device (20.37 on): present from the moment the device has started (just after the web server, at each start of the firmware) and from then on, in standby and when shut down too; absent on older firmware. Below |
| `src.p` | object | The network player. **Present only while the player runs**: absent on firmware without it (20.16 and older), and absent while the player has not started. `src` as a whole is absent without the licence key (M6) and when the DSP program has no source select |
| `p.st` | text | The player's state: `Off`, `Searching`, `Idle`, `Buffering`, `Playing`, `Paused` (the firmware's six; there is no `Stopped`). `Idle` keeps the last track's text |
| `p.c` | text | Who has the player: `lms` (Lyrion), `dlna` (a UPnP app), `radio`, or empty (nobody yet since the start) |
| `p.t`, `p.ar`, `p.al` | text | Title, artist, album (UTF-8, escaped as JSON). Radio: what the station sends |
| `p.d` | number | The track's length, s, one decimal; 0 when unknown (radio) |
| `p.e` | number | The position, s, one decimal: as the player last counted it, at most 250 ms old when read |
| `p.f` | text | The format line (`FLAC 96/24`). Not used |
| `p.sv` | text | The Lyrion server's IPv4 address, empty while none is connected. **Private**: never shown, left out of the diagnostics |
| `p.hp` | number | Lyrion's web port (9000) |
| `p.cv` | text | Lyrion's cover ID for local files, else empty |
| `p.au` | text | An artwork address: from Lyrion for radio and plugins (an `http(s)` address, or a path on the Lyrion server), from a UPnP app (the server's `albumArtURI`, an `http(s)` address on the local network), empty for the radio. **Private**: left out of the diagnostics |
| `p.ly`, `p.dl`, `p.ra` | 0, 1 | Lyrion, the UPnP renderer, the radio switched on. Not used |
| `p.ri`, `p.rv`, `p.rm`, `p.pm`, `p.rw` | | The station playing, the station list's revision, why the station stopped, why the last track was not played, the station's website. Not used |
| `p.v`, `p.lp` | 0, 1 | Lyrion's volume link, Lyrion sends PCM. Not used |
| `p.pp` | 1 | 20.34 on: plain play `np:6` and plain pause `np:7` are there (they are from 20.28, but 20.28 to 20.33 do not say so). Absent before 20.34 |

`src.u`, the USB audio device (20.37 on), as recorded on 20.71, and on 21.07 (with `i`, 20.82 on):

```
"u":{"c":1,"s":0,"r":48000,"p":0,"n":"Not streaming"}
"u":{"c":1,"s":0,"r":44100,"p":0,"n":"Not streaming","i":0}
```

| Key | Type | What it is |
|---|---|---|
| `u.c` | 0, 1 | A computer has the device configured (attached and set up). 0 with no computer, and while shut down (the device leaves the computer then) |
| `u.s` | 0, 1 | The computer streams to it |
| `u.r` | number | The rate the computer last set, Hz (44100 to 192000), for both directions: the stream's rate while it streams; while nothing streams, the last one set (48000 seen on 20.71). From 20.82 a recording sets it too: a recording alone moves `u.r` while `u.s` stays 0 |
| `u.p` | 0, 1 | The stream plays: USB is the source and the output is USB's |
| `u.n` | text | The rate line, as the panel shows it: `192 kHz · 24-bit` while the computer streams, else `Not streaming`, or `No computer`. **The `usb_format` sensor** (0.4.1). A computer that only records is "Not streaming": `u.s` and `u.n` are the playback stream's |
| `u.i` | 0, 1, 2 | 20.82 on, always in `u` (after `n`): what the computer records. **0** it does not record (and with no computer); **1** the recording carries the preamp's outputs 1 and 2 after all processing; **2** it receives exact silence, and `u.iw` says why. **The `usb_recording` sensor** (0.4.3) |
| `u.iw` | text | 20.82 on, **only while `u.i` is 2** (after `i`): why the recording receives silence, below. Plain text in the firmware's words, not translated, no character JSON escapes |

**The reasons (`u.iw`),** in the order the firmware tests them: the first that applies is shown.

| Text | When |
|---|---|
| `a restart` | A restart is under way |
| `full speed: 48000 Hz at most` | The USB device runs at full speed and the recording asks for more than 48 kHz (the DSP Preamp's device runs at high speed, so not seen there) |
| `standby` | The preamp is in standby |
| `a firmware upload` | The audio output is stopped for a firmware upload |
| `the clocks start` | The audio clocks are not running yet, or are in their 200 ms of silence after a start |
| `the network player plays at <N> Hz` | The network player holds the output at another rate than the recording's (`<N>` in Hz: `the network player plays at 192000 Hz`) |
| `<holder> plays at <N> Hz` | Another source holds the output at another rate: the holder's own short name in place of "the network player". In normal use none: the only other holder at another rate is a bench source of the firmware's console (`bench`); USB playback and the recording share the computer's one rate |
| `the clocks change to the recording's rate` | Nothing holds the output, and the clocks are being moved to the recording's rate (also while the test tone runs, which holds no output but keeps its rate) |

The texts with a rate carry it, so `u.iw` changes when the rate holding the output changes (a track at another rate).

### `nr`, the player's revision

- In every status (`/dsp/poll/<page>`, a wait's reply), in the state and in `/dsp/np`. 0 at each start of the
  firmware, then +1 whenever the player's part changes: its state (`st`), the server, the format, who has the
  player, the title, artist, album or cover, the length, a station's messages or website, the stream's measured
  rate (`src.n`), and a **position that jumps** (a seek, or a position more than 2.5 s off what was counted).
  From 20.76 also a change of the USB part (below).
- **Not raised by the position running on.** While a track plays, `nr` stays put; `e` moves without it. So a client
  that reads the player only when `nr` moves reads it once per track, per pause and per seek, and counts the
  position on itself from when it read it.
- **A held wait ends on it:** `nr` is part of the page-9 status the tag `w` is taken from (section 9), and the main
  loop compares the tag on each pass, so a change of `nr` answers a held `/dsp/wait` (`wa` 1) as any other status
  change does.
- `r` is not raised by the player's changes, nor by `np` and `seek` (below): only `src`, `ra` and the other
  settings raise it.

### What a change of the USB part moves

**From 20.76: `nr`, at most once a second; never `r`.** A change of what `src.u` shows (a computer attaching or
leaving, a stream starting or stopping, its rate or bit depth, the stream starting or ceasing to play, the USB
device starting; from 20.82 also `i`, or the text of `iw`) raises `nr` by one. Within a second of the last raise nothing more is raised; once the second is
over, `nr` is raised once more if the USB part is then not what was last announced. So:

- **The latest state is always announced:** a change is followed by a raise within about a second, and a
  `/dsp/np` read after it shows the change. A run of quick changes costs at most one raise a second.
- **A change undone within the second may raise nothing:** what was announced is again what the part shows.
- **`nr` can move while a track plays, with the track and its position unchanged.** A client reads `/dsp/np` when
  `nr` moves, as for any change of the player, and takes the track's fields as they come: `e` is the position as
  the player counts it, which runs on undisturbed.
- A held wait ends on it, as on any change of `nr` (the tag follows the page-9 status, which carries `nr`).

**20.37 to 20.75: neither `r` nor `nr`, and the USB part is not in the status,** so a computer attaching or
leaving, a stream starting or stopping, or its rate changing ends no held wait and shows in no poll. `src.u` is
read again only with the state (when `r` moves) or with `/dsp/np` (when `nr` moves). One path moves `nr` all the
same: while USB is the source, a stream at another rate changes the rate the DSP measures (`src.n`), and that
raises `nr` like any other change of `src.n`.

### `GET /dsp/np`

`{"nr":<n>,"src":{…as in the state…}}`, about 300 bytes (315 measured on 20.27, Lyrion idle), under the same lock as
the state, so `nr` and `src` belong together. `{"nr":<n>,"src":null}` when `src` is absent from the state. 404 on
firmware 20.16 and older. It changes nothing and sets nothing off.

### The commands

| Command | What it does | Answer |
|---|---|---|
| `src:0`, `src:1`, `src:3` (20.37 on) | The source: S/PDIF, the network player, USB. A note on the front panel. Raises `r`, also when the source chosen is the one already playing | `{"r":…}`; 400 for another value, and for every value without the licence key (then `src` is absent from the state); 409 when shut down |
| `src:2` | Steps the source: S/PDIF, Network, then USB (20.37 on; before, S/PDIF and Network) | the same |
| `np:1` | **Play / pause: a toggle, in every case** (below) | `{"r":…}` (`r` unchanged); 400 when the player has not started |
| `np:6`, `np:7` (20.28 on) | **Play, pause:** each only what it says (below) | the same; 400 before 20.28 |
| `np:2`, `np:3` | Next, previous (below) | the same |
| `np:5` | Stop (below) | the same |
| `seek:<s>` | Jump to that position of the track, s (0 to 86400, decimals taken) | the same; 400 outside that range or when the player has not started |

`np:4` and any other value: 400. From 20.34 the answer to a request with `np` or `seek` adds whether the player took
it: `{"r":…,"ok":1}`, or `{"r":…,"ok":0,"why":"<reason>"}`, still with HTTP 200, and nothing is kept for later
(below). With several in one request the last decides. The reasons, every one the firmware has:

| `why` | When | For |
|---|---|---|
| `no Lyrion server` | Lyrion (or nobody yet) has the player and no Lyrion server is connected (or Lyrion is switched off) | `np:1`, `np:2`, `np:3`, `np:5`, `np:6`, `np:7`, `seek` |
| `no station on` | The radio has the player and no station is on (playing or paused) | `np:1`, `np:6`, `np:7` (the radio's `np:2`, `np:3`, `np:5` are the station list's own: always `"ok":1`) |
| `a live stream` | The radio has the player: a station cannot be sought | `seek` |

UPnP never drops one (`"ok":1`). Before 20.34 the answer has neither key.

**`src:3`, USB, is taken whatever USB is doing:** with no computer attached, with nothing streaming, in standby, and
on a firmware whose USB device has not started; as on the front panel, USB is then chosen and silent. Choosing USB
stops what the network player plays (Lyrion and UPnP as `np:5` does, the radio's station stops), so the player's
state moves and `nr` with it. A track the network player starts later switches the source back to Network. The only
refusals are those of every `src`: 400 without the licence key, 409 when shut down.

What each does, by who has the player (the firmware's source):

| | Lyrion (`lms`, or nobody yet) | UPnP (`dlna`) | Radio |
|---|---|---|---|
| `np:1` | Lyrion's own mode decides: playing → pause, paused → resume, stopped → play | playing or starting → pause, else play | paused → play, else pause. While no station plays: 20.33 and older keep it, and it toggles the next station as it starts (it starts paused); 20.34 on drop it (`"no station on"`) |
| `np:6` | playing: nothing; paused: resume; stopped: play | playing or starting: nothing; else play | paused: play; else nothing; no station on: dropped (20.34 on) |
| `np:7` | pause (already paused or stopped: nothing changes) | playing or starting: pause; else nothing | playing: pause; else nothing; no station on: dropped (20.34 on) |
| `np:2` | the next track of Lyrion's playlist | the next track the app has given, else the track is ended early so the app sends its next; with the preamp's queue playing, the next in it | the next station (raises `r`) |
| `np:3` | the previous track | **the track again from its start** (with the queue playing: the previous in it) | the previous station (raises `r`) |
| `np:5` | Lyrion stops (its playlist stays) | the stream stops, the track stays | the station stops |
| `seek` | Lyrion restarts the stream there | the stream is opened again there (not for M4A and Ogg, not when the length is unknown) | does nothing: live (20.34 on, `"ok":0,"why":"a live stream"`) |

**Play and pause up to 20.27 are one toggle.** 20.17 to 20.27 have no plain play and pause keys; 20.28 to 20.33 have
them but do not say so; from 20.34 `src.p.pp` says so. Lyrion's toggle follows Lyrion's mode as the player last
read it (every 2 s while playing), the others the player's own state. So where `pp` is absent the integration sends
`np:1` for **play only when the player is `Paused`, or `Idle` with Lyrion or UPnP**, and for **pause only when it is
`Playing` or `Buffering`**; otherwise it sends nothing (play on an idle radio would pause the next station). Before it decides, it reads `/dsp/np` again if the last status it has
shows an `nr` newer than the player part it holds, and, while it polls (no push), it reads the status first.
**Where `pp` is 1** (0.4.1 on) it sends play as `np:6` and pause as `np:7`, as they are, from every state, with no
read first: the firmware does nothing where the player is already so. It never sends `np:1` there. No version
numbers are compared: a 20.28 to 20.33 player, which has the keys but does not say so, gets the guarded `np:1`.

**Lyrion with no server.** Up to 20.33 a command for Lyrion (`np`, `seek`) while no server is connected is kept by
the player and sent when a server connects, possibly much later; the radio keeps an `np:1` sent with no station
playing (above). **From 20.34 such a command is dropped,** and the answer says so (`"ok":0` with `"why":"no Lyrion
server"` or `"no station on"`); a command taken just before the server or the station went is cleared too, so it
cannot act later. UPnP never drops one: the renderer acts on the track it holds. Where `pp` is absent the integration
does not send play with the player in `Off` or `Searching`, nor to an idle radio.

### By the device's state

| State | `/dsp/np`, `src.p` in the state | `np`, `seek`, `src` |
|---|---|---|
| Awake | As above | As above |
| Standby (`sb` 1) | As above: standby switches the DAC and the supplies off; the player is not stopped and may go on playing into the switched-off output. `src.u` stays (the USB device stays attached and throws away what it is sent) | Taken, as every command in standby; `src:3` too |
| Shut down (`sd` 1) | As above, with the player's output held (no I2S). `src.u` stays, with `c` 0: the USB device has left the computer | **409** `{"err":"shutdown"}`, as every command but `shutdown:0` |
| The player not started (just after a start, or no licence key) | No `p` (no key: no `src`, `/dsp/np` `"src":null`) | 400 |
| Nothing loaded (`st` `Idle` or `Searching`, `c` empty) | `st` and empty texts (`Idle` may keep the last track's) | Taken; see "Lyrion with no server" |
| Radio playing | `c` `radio`, `d` 0, title and artist as the station sends them, no cover | `np:2` / `np:3` step stations; `seek` does nothing |

### The cover

Built as the preamp's own web page builds it, from `c`, `sv`, `hp`, `cv`, `au`, but at 300 px where the page asks
150 (0.4.1 on; 0.4.0 asked 150):

| Who has the player | Cover |
|---|---|
| Lyrion, `au` an `http(s)` address | `http://<sv>:<hp>/imageproxy/<au, %-encoded>/image_300x300_o` (Lyrion fetches and resizes it) |
| Lyrion, `au` a path | `http://<sv>:<hp>/<au>` |
| Lyrion, `cv` | `http://<sv>:<hp>/music/<cv, %-encoded>/cover_300x300_o` (Lyrion scales it) |
| UPnP | `au` when it is an `http(s)` address |
| Radio, or nothing of the above | none (the page looks covers up on the internet; the integration does not) |

The address is on the owner's network. Home Assistant fetches the image itself and shows it through its own image
proxy (`media_image_remotely_accessible` is false), so the address never reaches a browser or the entity's
attributes. **The size is the address's:** Home Assistant asks the entity for no size (its image proxy fetches the
address as it is and does not scale it), so the integration picks it: 300 px from Lyrion (owner, 2026-12-11).
A Lyrion `au` that is a path on the server is fetched as it is (no size in it). A UPnP server's `albumArtURI` has
the size the server gives, and nothing is asked of it; the radio has no cover.

### What 0.4.0 does with it

- **Which device gets them:** `source` when the state has `src.s` and `src.p` (so 20.04 to 20.16, which report
  `src.s` but have no player, keep their 21 entities); `player` when the state has `src.p`. Decided at set-up.
  When `src.p` goes later (the player stopped, the licence lock), both are unavailable until it is back.
- **Reads:** the state carries `src.p` whole, so a state read (when `r` changed, and after a command) needs
  nothing more. `/dsp/np` is read **only when a status the integration already gets (the wait's reply, or the 3 s
  poll) shows an `nr` other than the one of the player part it holds**, and once after `np` or `seek`. Never on a
  timer: a track playing for a minute costs no request. Counted in the diagnostics (`part_reads`).
- **The media player** shows: off in standby or shut down; else playing, paused, buffering, or idle (`Idle`, `Off`,
  `Searching`); title, artist, album; the length; the position with the time it was read (Home Assistant counts on
  from there; the position is taken again only when it is off what was counted by more than 1.5 s); the cover; the
  source and the source list; who has the player as the attribute `controller` (`lyrion`, `upnp`, `radio`).
  It does: play, pause, stop, next, previous, seek (not while the radio plays, nor with no length), select source.
  **No volume, no mute, no on and off:** they stay the Master Volume, Mute, Standby and Shutdown entities (owner,
  2026-12-11). No browsing, no play-media, no stations.
- A refused command (400, 409) raises an error and changes nothing shown; from 0.4.2 a dropped one too (below).

### What 0.4.1 adds

- **USB, the source's third option,** only where the state reports the USB part `src.u` (20.37 on). The DSP
  Preamp's source list is data (`models.py`: S/PDIF, Network, USB); the protocol's key for the source gives the
  device's value of each option (0, 1, 3) and the one offered only with a key in the reply (3, with `src.u`). So
  the Source select's options and the media player's source list are S/PDIF and Network on 20.17 to 20.36 and on a
  device whose USB part is not there yet, and S/PDIF, Network and USB from the first reply that has it: without a
  reload, as each state and `/dsp/np` read is taken in. Choosing USB sends `src:3`, whatever USB is doing; what
  the firmware refuses (409 when shut down, 400 without the licence key) is Home Assistant's error for that call,
  with the firmware's reason. A state that says 3 on a device that offers no USB shows unknown, as 0.4.0 showed it,
  with one line in the log.
- **USB's rate line, shown as S/PDIF's is:** 0.4.0 shows S/PDIF's rate line as a sensor (SPDIF Input Sample Rate,
  from the status) and nothing more of S/PDIF on the source or the media player; so USB's (`src.u.n`) is a sensor,
  USB Input Sample Rate, for a device whose first state has the USB part. **On 20.37 to 20.75 it is as fresh as
  the last state or `/dsp/np` read:** a change of the USB part moves neither `r` nor `nr` there (above), so the
  integration reads nothing for it, and no timer reads it. It follows at the next change of anything else (a
  setting, the player, the rate the DSP measures while USB plays), and at once after any command. From 20.76 it
  follows within about a second (0.4.2, below).
- **Plain play and pause** where the player's part has `pp` 1 (20.34 on): play is `np:6`, pause is `np:7`, sent at
  once with no read first; the part is read once after it, as after every player command. Elsewhere 0.4.0's
  guarded `np:1` stays (above).
- **The cover at 300 px** from Lyrion (0.4.0: 150), the cover and the image proxy as above.
- **The media player while USB is the source** is as it is while S/PDIF is: the network player, with what it last
  played (choosing USB stops it, so it is idle). Its source list gains USB where the select does.

### What 0.4.2 does with it

- **Changes of the USB part arrive** on 20.76 on, with nothing new in the integration: a change raises `nr`, the
  held wait (or the 3 s poll) sees it, and `/dsp/np` is read once, as for any change of the player. So USB Input
  Sample Rate, and the source's options when the USB device starts, follow within about a second; a run of quick
  changes costs at most one read per raise, so about one a second. No timer.
- **A track playing meanwhile is not disturbed:** a `/dsp/np` read brought on by a USB change carries the same
  track and a position that runs on as counted, so the media player keeps its state and title, and its position
  (taken again only when it is more than 1.5 s off what was counted) does not jump.
- **A dropped command is shown:** where the answer to `np` or `seek` carries `"ok":0`, the call fails in Home
  Assistant with the firmware's reason, as a translated message: no Lyrion server is connected, no radio station is
  on, a live stream cannot be sought; a reason this version does not know is shown in the firmware's own words.
  Nothing is read for it (nothing changed). `"ok":1`, and an answer without `ok` (before 20.34), succeed as before.

### What 0.4.3 adds

- **USB Recording** (`usb_recording`), a sensor with three states, **Off, Recording, Silent**, for `u.i` 0, 1 and 2;
  while Silent, the attribute **Reason** carries `u.iw` in the firmware's words (it is the device's own text and
  carries a rate); no attribute in the other states. A value of `u.i` this version does not know is shown as
  unknown, and logs nothing. The entity exists where the state at set-up carries `src.u.i` (20.82 on, decided by the
  key, never by the firmware's number); on 20.37 to 20.81 the 24 entities are as they were.
- **It arrives as the rest of the USB part does:** a change of `i` or `iw` raises `nr` (at most once a second, the
  last state always announced within about a second), and `/dsp/np` is read once for it. No timer and no other
  request. `r` is not raised, so no state is read for it.
- **A recording does not disturb the player:** it changes only `src.u`, so the media player keeps its state, title
  and position while a recording starts, falls silent or stops.
