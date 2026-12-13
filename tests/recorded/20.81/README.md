# Replies recorded from board 1, firmware 20.81

Recorded 2026-12-13 from board 1 with `curl`, read only: nothing was sent that changes the preamp. The state's
`fr` is `20.81`. The source was USB (`src.s` 3), a computer attached and streaming at 192 kHz, so the USB part
plays; the network player idle with nobody holding it since the start (`c` empty), Lyrion connected, the last
track's text kept. `nr` is 9: the computer's stream had started a moment before, and from 20.76 a change of the
USB part raises `nr` (docs/interface.md, section 10).

| File | Request | Notes |
|---|---|---|
| `state.json` | `GET /dsp/state` | Cleaned (below). New since 20.71: `src.usbfs` (20.72), a service setting of the USB input, before `u` |
| `state.headers.txt` | its headers | `Content-Length` is the cleaned body's (received: 4,081 bytes) |
| `np.json` | `GET /dsp/np` | `nr` and `src` alone; the same `src` as in the state. Cleaned (below). Received: 366 bytes |
| `np.headers.txt` | its headers | `Content-Length` is the cleaned body's |
| `poll_9.json` | `GET /dsp/poll/9` | 97 bytes; `nr` 9. Nothing of USB in it but `nr` |
| `poll_9.headers.txt` | its headers | |

**Cleaned before saving:**

- `id` (the device ID, the unit's Ethernet MAC) is replaced by `0200005E0001`, a made-up, locally administered
  address, as in the earlier recordings.
- `ir.k` (the codes learned from a remote) is emptied to `[]`.
- `src.p.sv` (the Lyrion server's address on the owner's network) is replaced by `192.0.2.145`, an address
  for documentation.

Every other byte is as received. The track's title, artist and album are a real album's, kept as they are.
The raises of `nr` for the USB part (one a second at most), the USB part's other states, the commands and their
answers (`ok`, `why`) are built by `tests/fake_preamp.py` as docs/interface.md, section 10, describes them:
commanding the real preamp needs the owner's word.
