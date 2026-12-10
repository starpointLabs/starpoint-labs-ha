"""The waiting task never ends by an error. Whatever is raised while waiting or taking a reply in (but a cancel) is
logged once per kind, counted, the 3 s poll comes back, and waiting is tried again after a pause. Should the task
end all the same, its done-callback switches the poll on: the entities never stand still while they show as
available.

The same stand-in as tests/test_push.py: a preamp on firmware 20.08 that holds a wait for 0.6 s."""

from __future__ import annotations

import asyncio
import logging

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starpoint_labs import coordinator as coordinator_module
from custom_components.starpoint_labs.const import SCAN_INTERVAL
from custom_components.starpoint_labs.coordinator import StarpointCoordinator
from custom_components.starpoint_labs.protocols.dsp_http import DspHttpDevice
from tests.fake_preamp import FakePreamp
from tests.test_push import _setup, until

VOLUME = "number.dsp_preamp_master_volume"
POLL_S = SCAN_INTERVAL.total_seconds()


@pytest.fixture(autouse=True)
def short_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordinator_module, "PUSH_MARGIN", 0.5)
    monkeypatch.setattr(coordinator_module, "PUSH_RETRY", 0.3)
    monkeypatch.setattr(coordinator_module, "PUSH_NO_ROOM", 0.4)
    # The longest pause after repeated unexpected errors (10 s doubling to 5 min in use)
    monkeypatch.setattr(coordinator_module, "PUSH_UNEXPECTED_MAX", 0.6, raising=False)


@pytest.fixture
async def fake20():
    f = FakePreamp(firmware="20.08")
    f.hold_s = 0.6
    await f.start()
    yield f
    await f.stop()


def _c(entry: MockConfigEntry) -> StarpointCoordinator:
    return entry.runtime_data.coordinator


def _polling(c: StarpointCoordinator) -> bool:
    """The 3 s poll is on and scheduled."""
    return not c.waiting and c.update_interval == SCAN_INTERVAL and c._unsub_refresh is not None


def _task_alive(c: StarpointCoordinator) -> bool:
    return c._waiter is not None and not c._waiter.done()


def _logged(caplog: pytest.LogCaptureFixture, kind: type[BaseException]) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.exc_info and r.exc_info[0] is kind]


async def test_an_unexpected_error_in_the_wait(
    hass: HomeAssistant, fake20: FakePreamp, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The review's case: a wait that raises RuntimeError. Afterwards the poll runs, the entity follows a change
    within the poll's time, the error is logged once however often it comes, and waiting starts again.

    The pause before a new try is longer than the poll's interval here, as it is in use (10 s against 3 s): each
    try stops the poll while its wait is out."""
    monkeypatch.setattr(coordinator_module, "PUSH_RETRY", POLL_S + 0.5)
    monkeypatch.setattr(coordinator_module, "PUSH_UNEXPECTED_MAX", POLL_S + 0.5, raising=False)
    broken = [True]
    real = DspHttpDevice.wait_for_change

    async def wait(self, token: str, limit: float):
        if broken[0]:
            raise RuntimeError("made to fail")
        return await real(self, token, limit)

    monkeypatch.setattr(DspHttpDevice, "wait_for_change", wait)
    entry = await _setup(hass, fake20)
    c = _c(entry)
    await asyncio.sleep(0.2)  # the first try failed
    assert _task_alive(c), "the waiting task ended"
    assert _polling(c)
    fake20.external_change(mv=-12.5)
    await until(lambda: hass.states.get(VOLUME).state == "-12.5", limit=POLL_S + 1.0)  # by the poll's own timer
    await until(lambda: c.wait_ends["unexpected"] >= 2, limit=POLL_S + 1.0)  # tried again, failed again
    assert _task_alive(c) and _polling(c) and not fake20.held
    assert len(_logged(caplog, RuntimeError)) == 1  # once per kind, with its traceback
    broken[0] = False
    await until(lambda: fake20.held == 1 and c.waiting, limit=POLL_S + 2.0)
    assert c.update_interval is None and _task_alive(c)


async def test_an_unexpected_error_in_the_state_read_after_a_wait(
    hass: HomeAssistant, fake20: FakePreamp, caplog: pytest.LogCaptureFixture
) -> None:
    entry = await _setup(hass, fake20)
    c = _c(entry)
    await until(lambda: fake20.held == 1)
    real = c.device.read_state
    calls = [0]

    async def read_state():
        calls[0] += 1
        if calls[0] == 1:
            raise RuntimeError("made to fail")
        return await real()

    c.device.read_state = read_state  # type: ignore[method-assign]
    fake20.external_change(mv=-12.5)  # the wait is answered; the state read after it fails
    await until(lambda: calls[0] >= 1 and (c._waiter is None or c._waiter.done() or not c.waiting))
    await asyncio.sleep(0.05)
    assert _task_alive(c), "the waiting task ended"
    assert c.wait_ends["unexpected"] == 1 and len(_logged(caplog, RuntimeError)) == 1
    await until(lambda: hass.states.get(VOLUME).state == "-12.5")
    await until(lambda: fake20.held == 1 and c.waiting)


async def test_an_unexpected_error_taking_the_reply_in(
    hass: HomeAssistant, fake20: FakePreamp, caplog: pytest.LogCaptureFixture
) -> None:
    entry = await _setup(hass, fake20)
    c = _c(entry)
    await until(lambda: fake20.held == 1)
    real = c.async_set_updated_data
    calls = [0]

    def set_updated_data(data):
        calls[0] += 1
        if calls[0] == 1:
            raise RuntimeError("made to fail")
        real(data)

    c.async_set_updated_data = set_updated_data  # type: ignore[method-assign]
    fake20.external_change(mv=-12.5)
    await until(lambda: calls[0] >= 1)
    await asyncio.sleep(0.05)
    assert _task_alive(c), "the waiting task ended"
    assert c.wait_ends["unexpected"] == 1 and len(_logged(caplog, RuntimeError)) == 1
    await until(lambda: hass.states.get(VOLUME).state == "-12.5")
    await until(lambda: fake20.held == 1 and c.waiting)


class _Fatal(BaseException):
    """Not an Exception: nothing in the loop catches it, so the task ends (the stand-in for a fault in the catch
    itself)."""


async def test_a_task_that_ends_anyway_switches_the_poll_on(
    hass: HomeAssistant, fake20: FakePreamp, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The done-callback: the poll is never off while no task is waiting."""

    async def wait(self, token: str, limit: float):
        raise _Fatal("made to end the task")

    monkeypatch.setattr(DspHttpDevice, "wait_for_change", wait)
    entry = await _setup(hass, fake20)
    c = _c(entry)
    await until(lambda: c._waiter is None or c._waiter.done())
    await asyncio.sleep(0.05)
    assert _polling(c), "the task ended with the poll off"
    assert len(_logged(caplog, _Fatal)) == 1
    fake20.external_change(mv=-12.5)
    await until(lambda: hass.states.get(VOLUME).state == "-12.5", limit=POLL_S + 1.0)
