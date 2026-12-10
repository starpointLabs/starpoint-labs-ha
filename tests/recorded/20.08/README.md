# Replies recorded from board 1, firmware 20.08

Recorded 2026-12-10 from board 1 with `curl`, read only: nothing was sent that changes the preamp. The state's
`fr` is `20.08`, `fb` `Dec 10 2026 00:28:50`.

| File | Request | Notes |
|---|---|---|
| `state.json` | `GET /dsp/state` | Cleaned (below). Preset A, master −34.5 dB, not muted, awake, no mode active, output groups at their defaults, `mg` 0. New since 20.04: `model`, `product`, `api`, `fp`, `ir`, `w`, `ws` |
| `state.headers.txt` | its headers | `Content-Length` is the cleaned body's (received: 3,764 bytes) |
| `poll_9.json` | `GET /dsp/poll/9` | 97 bytes. No S/PDIF source connected; `m` empty; `w` the tag (new since 20.04) |
| `poll_9.headers.txt` | its headers | |
| `wait_0.json` | `GET /dsp/wait/0` | A tag that is not the present one: answered at once, `"wa":0` |
| `wait_2.json` | `GET /dsp/wait/<the present tag>` | Held, then answered after 25.03 s with nothing changed: `"wa":2`, the same `w` |
| `wait.headers.txt` | the headers of both | No `Accept-Ranges` here, unlike the other replies |
| `not_found.json` | `GET /dsp/nothing` | `404`, as every unknown path; firmware before 20.08 answers `/dsp/wait/...` the same way |
| `not_found.headers.txt` | its headers | |

**Cleaned before saving:**

- `id` (the device ID, the unit's Ethernet MAC) is replaced by `0200005E0001`, a made-up, locally administered
  address.
- `ir.k` (the codes learned from a remote) is emptied to `[]`.
- No licence field is in this build's state, and no address is in any reply, so nothing else was changed.
  Every other byte is as received.

Also seen, not saved: both mDNS services, `_starpoint-labs._tcp` and `_http._tcp`, instance `DSP Preamp`, host
`dsp-preamp.local`, port 80, each with the TXT records `model=dsp-preamp`, `product=DSP Preamp`, `id=<device ID>`,
`fr=20.08`, `proto=dsp-http`, `api=1`.

The other endings of `/dsp/wait` (`wa` 1, 3 and 4, 503, a dropped connection) change the preamp or need a
restart to show, so they are built by `tests/fake_preamp.py` as `docs/interface.md`, section 9, describes them.
