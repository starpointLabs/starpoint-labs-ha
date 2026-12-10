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

# One cheap status request every few seconds; the full state only when the status's revision changed.
SCAN_INTERVAL: Final = timedelta(seconds=3)

# After a standby or shutdown command the device's main loop carries the request out a moment later: the state
# is read again this often until it shows the change.
SETTLE_TRIES: Final = 5
SETTLE_DELAY: Final = 0.2  # s
