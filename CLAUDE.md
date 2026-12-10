# Starpoint Labs: Home Assistant integration

A Home Assistant custom integration (domain `starpoint_labs`) for the Starpoint Labs product line. Today one
model, the DSP Preamp (ESP32-P4 "REV A", firmware 20.xx), over its HTTP interface (`dsp-http`: `/dsp/state`,
`/dsp/poll/9`, `/dsp/set/<commands>`), polled. Public on GitHub as `starpointLabs/starpoint-labs-ha`.

**Current task:** read the newest `P###` prompt for the integration in `C:\esp\dsp-preamp-docs\coordination`
(start with its `README.md`), carry it out, and write the matching `R###` report there.

## Standing rules

- New code only in `C:\esp\starpoint-labs-ha`.
- **Read only:** `C:\esp\dsp-preamp-docs` (except reports in `coordination`) and `C:\esp\dsp-preamp` (the
  firmware; another session works there). Never change the firmware; requests to it go in the report.
- **Never touch:** `S:\`, `T:\`, any `secrets.yaml`, `C:\esp\keys`, or the owner's Home Assistant machine.
- **The real preamp:** reading its state (`/dsp/state`, `/dsp/poll/9`) is allowed. No command, upload or
  anything else that changes it without the owner's word at that moment.
- **Which source wins:** the firmware source for what the interface does today; v13.40's YAML and source for
  what each DSP Preamp entity must be; then the documents.
- **Unknowns are never guessed:** mark them `CONFIRM` in the code and list them in the report.
- Python tools and packages only in `.venv` inside this repo (git-ignored). Nothing installed globally.
- **Version** in `custom_components/starpoint_labs/manifest.json` only; a new number for every delivered
  version, and the release tag is that number exactly (`0.2.0`).
- One commit per task, clear messages. Never commit `.venv` or caches.
- **Public repository.** One remote, `origin`, on GitHub, and it is public. Only this folder is public: nothing
  from another folder goes into it without the owner's word.
- **Pushing:** only `main`, and release tags by name. Never `--all`, `--mirror`, `--tags` or `--force`. The
  branch `local-history` is never pushed. Every push is on the owner's word at that moment.
- **Nothing private in a commit:** no passwords or tokens, no local addresses (use `192.0.2.x` or
  `dsp-preamp.local`) or paths beyond what a reader needs, nothing from the firmware's source beyond the
  interface. Never handle a GitHub password or token.
- **One integration for the product line:** a function is defined once, generically (`functions.py`); a
  product's entry is data (`models.py`); a new protocol is a new module in `protocols/`. The domain
  `starpoint_labs` and the unique-ID rule of 0.2.0 (`<entry id>_<function>`, `_<n>` for a numbered one) never
  change. No entity class for one product; reserved function IDs (docs/interface.md, section 8) only for their
  meaning, and only once a firmware reports one.
- English. User-facing texts in `strings.json` / `translations/en.json`, not in code.
- Stop at the end of the prompt and write the report.

## Facts that bite

- The preamp answers **one request at a time**, and its page polls every 50 ms while open. Ask seldom:
  `/dsp/poll/9` every 3 s, the full `/dsp/state` only when the poll's `r` changed, and at once after a command.
- `/dsp/poll/0` to `/dsp/poll/8` make the firmware read meters for that page: never use them here.
- A command bumps `r`, which wakes the front panel ("wake on app") and can put a note on it. Polls do neither.
- Shut down: every command except `shutdown:0` gets 409 `{"err":"shutdown"}`. Core not started: 503.
- Before 20.06 the preamp reports no `model`: its keys make it a DSP Preamp (`CONFIRM`).

## Layout

```
custom_components/starpoint_labs/   the integration
  device.py, protocols/             the device interface and the protocols (no Home Assistant in them)
  functions.py                      the twelve functions, defined once; the reserved IDs
  models.py                         the model registry: data only (the DSP Preamp's entry is its names)
  entity.py                         one generic entity class per entity type
tests/                              pytest; fake_preamp.py, second_model.py (test-only), recorded/ (real replies)
docs/interface.md                   the interface, entity by entity; functions (1), adding a product (7), reserved (8)
```

Run the tests: `.venv\Scripts\python -m pytest`. Lint: `.venv\Scripts\python -m ruff check .`
