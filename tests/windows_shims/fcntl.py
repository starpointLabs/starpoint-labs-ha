"""Test-only stand-in for the Unix module fcntl, so Home Assistant's test plugin imports on Windows.

Home Assistant imports fcntl in homeassistant/runner.py for its single-instance lock file, which tests never
take. Nothing here is part of the integration. Every function raises if it is ever called.
"""

LOCK_EX = 2
LOCK_NB = 4
LOCK_UN = 8


def flock(fd, operation):
    raise OSError("fcntl.flock is not available on Windows (test stand-in)")


def fcntl(fd, cmd, arg=0):
    raise OSError("fcntl.fcntl is not available on Windows (test stand-in)")
