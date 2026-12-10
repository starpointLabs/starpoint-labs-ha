# Replies recorded from board 1, firmware 20.04

Recorded 2026-12-09 from board 1 (`dsp-preamp.local`) with `curl`, read only. The state's
`fr` is `20.04`, `fb` `Dec  9 2026 08:29:58` (build `f67f1085`, firmware commit `231e0af`).

| File | Request | Notes |
|---|---|---|
| `state.json` | `GET /dsp/state` | 3,500 bytes, as received. Preset A, master −30.0 dB, not muted, awake, no mode active, output groups at their defaults, `id` empty, `mg` 0 |
| `state.headers.txt` | its headers | |
| `poll_9.json` | `GET /dsp/poll/9` | 80 bytes. No S/PDIF source connected (`k` 0, `s` "No signal"); `m` empty (page 9 reads no meters) |
| `poll_9.headers.txt` | its headers | |

Measured from the PC the same evening: `/dsp/poll/9` 2 to 16 ms, `/dsp/state` 6.4 ms, each on a new
connection. `/dsp/nothing` answers 404 `{"err":"not found"}`.

No command was sent to the board. Replies for other states (standby, shut down, 409, 503) are built by
`tests/fake_preamp.py` as `docs/interface.md`, section 5, describes them.
