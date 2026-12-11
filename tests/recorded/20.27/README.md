# Replies recorded from board 1, firmware 20.27

Recorded 2026-12-11 from board 1 with `curl`, read only: nothing was sent that changes the preamp. The state's
`fr` is `20.27`. The network player was idle: Lyrion connected, the last track's text kept, the source Network.

| File | Request | Notes |
|---|---|---|
| `state.json` | `GET /dsp/state` | Cleaned (below). New since 20.08: `src.p`, the network player (docs/interface.md, section 10); `src.tone` 0 (it was −1 without a player) |
| `state.headers.txt` | its headers | `Content-Length` is the cleaned body's (received: 4,030 bytes) |
| `np.json` | `GET /dsp/np` | `nr` and `src` alone; the same `src` as in the state. Cleaned (below). Received: 315 bytes |
| `np.headers.txt` | its headers | `Content-Length` is the cleaned body's |
| `poll_9.json` | `GET /dsp/poll/9` | 98 bytes; `nr` 41, the player's revision |
| `poll_9.headers.txt` | its headers | |

**Cleaned before saving:**

- `id` (the device ID, the unit's Ethernet MAC) is replaced by `0200005E0001`, a made-up, locally administered
  address, as in the 20.08 recording.
- `ir.k` (the codes learned from a remote) is emptied to `[]`.
- `src.p.sv` (the Lyrion server's address on the owner's network) is replaced by `192.0.2.145`, an address
  for documentation.

Every other byte is as received. The track's title, artist and album are a real album's, kept as they are.
Playing, paused and the other states, and the commands, are built by `tests/fake_preamp.py` as docs/interface.md,
section 10, describes them: commanding the real preamp needs the owner's word.
