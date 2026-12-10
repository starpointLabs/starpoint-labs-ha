"""Constants for the Starpoint Labs integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "starpoint_labs"
MANUFACTURER: Final = "Starpoint Labs"

CONF_MODEL: Final = "model"  # the entry's model: as the device reported it (or as recognised)
CONF_PROTOCOL: Final = "protocol"  # the protocol it was identified through: a key of protocols.PROTOCOLS

DEFAULT_PORT: Final = 80
# The form's suggestion: the DSP Preamp's mDNS host name, the one product so far.
DEFAULT_HOST: Final = "dsp-preamp.local"

# Without push: one cheap status request every few seconds; the full state only when the status's revision changed.
SCAN_INTERVAL: Final = timedelta(seconds=3)

# Push (a device that holds a request until it changes): a wait's own time limit is the device's longest hold plus
# this, so the device's "nothing changed" answer always comes first and a dead connection shows soon after.
PUSH_MARGIN: Final = 10.0  # s
# After a wait ended other than with an answer (the device busy, a reply not understood, the connection lost or
# timed out, the device restarting), the device is polled for this long before the integration waits again.
# Each pause here is longer than SCAN_INTERVAL: a wait stops the poll, so the poll runs between two tries only then.
PUSH_RETRY: Final = 10.0  # s
# After an error nobody expected (a fault in the integration, not an answer of the device's), the pause before the
# next try doubles from PUSH_RETRY with each one in a row, up to this: a fault that repeats costs one try every
# few minutes, not one every 10 s. The poll runs meanwhile, so the entities follow the device all the same.
PUSH_UNEXPECTED_MAX: Final = 300.0  # s
# The device held as many waits as it can for other clients ("no room"): polled for this long, then asked again.
# Longer than the device's 25 s hold, so a place held by another client has been answered at least once by then.
PUSH_NO_ROOM: Final = 30.0  # s
# A device whose state offers waiting answered the wait with 404 (a preamp that is just starting might, for a
# moment): polled for this long, then asked again, not never: one request a minute against twenty
# polls costs nothing, and a 404 that passes costs a minute of polling at most.
PUSH_NOT_FOUND_RETRY: Final = 60.0  # s

# After a standby or shutdown command the device's main loop carries the request out a moment later: the state
# is read again this often until it shows the change.
SETTLE_TRIES: Final = 5
SETTLE_DELAY: Final = 0.2  # s
