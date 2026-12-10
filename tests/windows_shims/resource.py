"""Test-only stand-in for the Unix module resource (see fcntl.py beside it).

Home Assistant imports it in homeassistant/util/resource.py to raise the open-file limit at start-up, which
tests never do. Nothing here is part of the integration.
"""

RLIMIT_NOFILE = 7


def getrlimit(resource):
    return (8192, 8192)


def setrlimit(resource, limits):
    return None
