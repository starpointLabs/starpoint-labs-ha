# Replies recorded from board 1, firmware 21.07

Recorded 2026-12-16 from board 1 with `curl`, read only: nothing was sent that changes the preamp. The state's
`fr` is `21.07`. The source was Network (`src.s` 1), a computer attached and neither streaming nor recording, so the
USB part is "Not streaming" with `i` 0 (`u.r` 44100, the rate the computer last set); the network player idle,
Lyrion holding it, the last track's text kept. `nr` is 238.

The USB part's `i` (20.82 on) is the only key the integration reads that is new since 20.81; nothing else in
`/dsp/state` or `/dsp/np` changed from 20.82 to 21.07 (docs/interface.md, section 10).

| File | Request | Notes |
|---|---|---|
| `state.json` | `GET /dsp/state` | Cleaned (below). Received: 4,102 bytes |
| `state.headers.txt` | its headers | `Content-Length` is the cleaned body's |
| `np.json` | `GET /dsp/np` | `nr` and `src` alone; the same `src` as in the state. Cleaned (below). Received: 385 bytes |
| `np.headers.txt` | its headers | `Content-Length` is the cleaned body's |
| `poll_9.json` | `GET /dsp/poll/9` | 101 bytes; `nr` 238. Nothing of USB in it but `nr` |
| `poll_9.headers.txt` | its headers | |

**Cleaned before saving:**

- `id` (the device ID, the unit's Ethernet MAC) is replaced by `0200005E0001`, a made-up, locally administered
  address, as in the earlier recordings.
- `ir.k` (the codes learned from a remote) is emptied to `[]`.
- `src.p.sv` (the Lyrion server's address on the owner's network) is replaced by `192.0.2.145`, an address
  for documentation.

Every other byte is as received (the header files with plain line ends, as the earlier recordings). The track's
title, artist and album are a real album's, kept as they are. A recording's other states (`i` 1 and 2, every reason
`iw`) are built by `tests/fake_preamp.py` as docs/interface.md, section 10, describes them: no recording ran while
these were read, and starting one is not the integration's to do.
