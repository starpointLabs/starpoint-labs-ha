# The preamp's HTTP interface, as the integration uses it

Written 2026-12-09 for integration 0.1.0 and updated for 0.2.0. What the DSP Preamp's firmware 20.04 does on
its `/dsp/` interface, and what each entity was under the preamp's earlier ESPHome firmware (v13.40), whose
names and behaviour the integration keeps.

The real replies recorded from board 1 (20.04, read only) are in `tests/recorded/20.04/`.

## 0. The three requests

| Request | Reply |
|---|---|
| `GET /dsp/state` | The whole state of the active preset, JSON, about 3.5 KB on board 1 today (up to about 7 KB with every part built). Keys on 20.04: `r rs a mv mu xm dm sb sd nr fr fv fb id dl g gm n vw og md so clip mg mf src cp cps lim c x` |
| `GET /dsp/poll/<page>` | Status and the meters of one page of the web page. With page 9: `{"r":…,"nr":0,"rs":0,"sb":0,"sd":0,"k":0,"s":"No signal","m":[],"pi":50}` (80 bytes) |
| `GET /dsp/set/<commands>` | `{"r":<revision>}`, or an error (section 5) |

Commands are `key:value` pairs separated by commas. The path is percent-decoded once and `+` becomes a space,
so a value never needs encoding for the keys the integration sends (digits, `-`, `.`).

**`r`** is the preamp's revision counter, a 32-bit number that starts anywhere (741176497 on board 1) and is
bumped on every settings change from any side (page, front panel, remote, a command), and by the power and
DSP-reset transitions. Only equality means anything.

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

The integration knows twelve **functions**, each defined once with no product in it
(`custom_components/starpoint_labs/functions.py`); the 21 entities are these twelve as the DSP Preamp shows them.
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

- **Which a device gets:** a function's entity exists when the first state and status of a set-up carry its
  key; a numbered function once per item of its list (four groups on the DSP Preamp today); `mode` only when
  `md.n` lists modes. Decided at each set-up of the entry: a firmware update that adds a key shows after the
  integration is reloaded. The DSP Preamp on 20.04 and 20.05 gets exactly the 21.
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
  bits. It touches no client marks.
- A poll that comes more than 1 s after the last poll of any kind first clears the meter peaks and clip bits.
  With no page open that is harmless (nobody sees them). With a page open it never happens (the page polls
  every 50 ms). The one case it touches: a page whose tab was hidden and comes back within 1 s of the
  integration's poll keeps one stale meter frame instead of starting clean. Request 1 in section 6 removes it.
- It does **not** bump `r`, so it does not wake the front panel and puts no note on it.
- It builds an 80-byte reply. Measured on board 1: 2 to 16 ms per request, a new connection each time.

**So the cheap request with no effect is `GET /dsp/poll/9`.** It carries everything that changes without
bumping `r`: `s` and `k` (the S/PDIF status, read by the preamp once a second without a revision change), and
`sb`, `sd`, `rs`.

### `/dsp/state`

Builds the JSON and changes nothing. Cost: about 3.5 KB, during which the preamp's main loop waits; measured
6.4 ms per request. Asked for only when `r` changed.

### `/dsp/set/…`

Any accepted change bumps `r`. On the front panel (not built in 20.04) that redraws the screen and, with "wake
on app" on, lights it; the group trim and mute, preset and mode commands also put a note on it. v13.40 did the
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
  with a higher address joins, the name passes to it, and the entry would then read and command the other unit;
  the integration does not notice this today. With more than one unit, add each from its discovery card or by its
  address, not by the shared name.

## 5. What the preamp answers, by state

| State | `/dsp/state`, `/dsp/poll/9` | `/dsp/set/…` |
|---|---|---|
| Restarting (firmware update, crash, power) | No connection: refused or timed out, for a few seconds (2.5 s measured for a planned restart) | the same |
| Core not started (manual run mode, or early in start-up) | **503** `{"err":"core not started"}` | 503, the same |
| DSP in reset or loading (`rs:1`, `ld:1`) | Answers; values are the stored settings | Taken (stored, written to the DSP after its restore) |
| Standby (`sb:1, sd:0`) | Answers | Taken, all keys (master, mute, groups, preset, mode, `standby:0`) |
| Shut down (`sb:1, sd:1`; `rs:1` once the DSP is held in reset) | Answers. `s` and `k` keep their last values: the status read stops while the DSP is in reset | **409** `{"err":"shutdown"}` for everything except `shutdown:0` |
| A bad key or value | | **400** `{"err":"bad"}` |
| Unknown path | **404** `{"err":"not found"}` | |
| Service lock (keys behind the service password; the integration sends none) | | 403 / 429, sent by 20.05 and older with the status line `500 Internal Server Error` and the body `{"err":"svc"}` / `{"err":"svcwait"}` |

Replies are sent in one piece with `Content-Length`, `Cache-Control: no-store`; the connection stays open
(HTTP/1.1). The server answers one request at a time, closes the least recently used connection when it needs a
socket, and logs any `/dsp/` request that takes 300 ms or more.

## 6. What the firmware could add

1. **Page 9 as a status-only poll** written down as the integration's (or a `GET /dsp/rev` with the same 80
   bytes), and the meter clearing of section 2 left to pages 0 to 8.
2. **A device ID in every build:** `id` filled from the Ethernet MAC even without the licence (planned for
   20.06).
3. **mDNS:** TXT records with the device ID and firmware version, on a service of its own (planned for 20.06 as
   `_starpoint-labs._tcp`). And a host name that differs between units, or a rule for two units.
4. **Push** (later): a long-poll or an event stream for `r` would replace the polling.
5. **A password:** when the interface gets one, how it is sent; the integration has one place for it.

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
   identify, the cheap status, the full state with a revision, commands, the named errors) and a line in
   `PROTOCOLS`. A function of section 8 keeps the ID and meaning set down there.

**Refused, with "update the integration":** an `api` newer than the integration knows, for a known model too,
in the config flow and at the set-up of an existing entry; an unknown model that reports no `api`; in
discovery, a `proto` the integration does not have. A device with no `model` that answers with the DSP
Preamp's keys (`og`, `md`, `mv`, `fr`) is a DSP Preamp (firmware before 20.06, which reports no `model`);
anything else is not a Starpoint Labs device.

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

Set down by the owner on 2026-12-09 so that their IDs never have to change. **Names and meanings only:** no
entity class, no text, no key and no command for any of them until a firmware reports one; each then becomes a
prompt of its own. The registry and the protocol refuse these IDs for any other use (`RESERVED` in
`functions.py`). Meters are not on the list and are not to be added: one reading every 3 s is useless, and
reading faster competes with the device's own page.

| Function | Entity type | Meaning |
|---|---|---|
| `source` | select | The input or source that plays |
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
