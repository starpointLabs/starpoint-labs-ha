# Replies recorded from board 1, firmware 20.71

Recorded 2026-12-12 from board 1 with `curl`, read only: nothing was sent that changes the preamp. The state's
`fr` is `20.71`. The source was USB (`src.s` 3), with a computer attached and nothing streaming; the network player
idle, Lyrion connected, the last track's text kept.

| File | Request | Notes |
|---|---|---|
| `state.json` | `GET /dsp/state` | Cleaned (below). New since 20.27: `src.u`, the USB audio device, and `src.p.pp`, which says plain play `np:6` and pause `np:7` are there (docs/interface.md, section 10) |
| `state.headers.txt` | its headers | `Content-Length` is the cleaned body's (received: 4,068 bytes) |
| `np.json` | `GET /dsp/np` | `nr` and `src` alone; the same `src` as in the state. Cleaned (below). Received: 352 bytes |
| `np.headers.txt` | its headers | `Content-Length` is the cleaned body's |
| `poll_9.json` | `GET /dsp/poll/9` | 99 bytes; `nr` 74. Nothing of USB in it |
| `poll_9.headers.txt` | its headers | |

**Cleaned before saving:**

- `id` (the device ID, the unit's Ethernet MAC) is replaced by `0200005E0001`, a made-up, locally administered
  address, as in the earlier recordings.
- `ir.k` (the codes learned from a remote) is emptied to `[]`.
- `src.p.sv` (the Lyrion server's address on the owner's network) is replaced by `192.0.2.145`, an address
  for documentation.

Every other byte is as received. The track's title, artist and album are a real album's, kept as they are.
The USB part's other states, the commands and their answers (`ok`, `why`) are built by `tests/fake_preamp.py` as
docs/interface.md, section 10, describes them: commanding the real preamp needs the owner's word.
