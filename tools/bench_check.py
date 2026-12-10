"""A check on a real DSP Preamp with the dsp-http protocol module alone (no Home Assistant). It sends commands:
run it only on the owner's word.

    .venv\\Scripts\\python tools\\bench_check.py dsp-preamp.local            # volume and mute
    .venv\\Scripts\\python tools\\bench_check.py 192.0.2.10 --preset         # and preset A -> B -> A

Reads the state; master volume down 1 dB and back; mute on and off; with --preset, preset to the other one
and back. The state is read after each step, and the preamp is put back as it was (master, mute, preset).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import aiohttp

sys.path.insert(0, str(Path(__file__).parents[1]))
from custom_components.starpoint_labs.device import Command
from custom_components.starpoint_labs.models import MODELS


@dataclass(frozen=True)
class Seen:
    """What this check looks at, from one state and one status."""

    revision: int
    volume: float
    muted: bool
    preset: int
    standby: bool
    shut_down: bool
    firmware: str


def show(label: str, st: Seen) -> None:
    print(
        f"{time.strftime('%H:%M:%S')}  {label:<28} r={st.revision} mv={st.volume:+.1f} mute={int(st.muted)} "
        f"preset={'AB'[st.preset]} sb={int(st.standby)} sd={int(st.shut_down)} fr={st.firmware}"
    )


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("host")
    ap.add_argument("--port", type=int, default=80, help="80; another port only for the fake preamp")
    ap.add_argument("--preset", action="store_true", help="also switch the preset to the other one and back")
    args = ap.parse_args()
    failures = 0

    def check(ok: bool, what: str) -> None:
        nonlocal failures
        print(f"          {'ok  ' if ok else 'FAIL'} {what}")
        failures += 0 if ok else 1

    async with aiohttp.ClientSession() as session:
        c = MODELS["dsp-preamp"].protocol.connect(args.host, args.port, session)

        async def get_state() -> Seen:
            state, status = await c.read_state(), await c.read_status()
            v, p = state.values, status.values
            return Seen(
                state.revision,
                float(v["volume"]),
                bool(v["mute"]),
                int(v["preset"]),
                bool(p["standby"]),
                bool(p["shutdown"]),
                state.firmware,
            )

        async def send(name: str, value: float | int | bool) -> None:
            await c.send(Command(name, value))

        before = await get_state()
        show("state before", before)
        if before.shut_down or before.standby:
            print("The preamp is in standby or shut down: nothing sent.")
            return 1
        try:
            await send("volume", before.volume - 1.0)
            st = await get_state()
            show("master -1 dB", st)
            check(st.volume == round(before.volume - 1.0, 1), "master is 1 dB lower")
            await send("volume", before.volume)
            st = await get_state()
            show("master back", st)
            check(st.volume == before.volume, "master is back")

            await send("mute", True)
            st = await get_state()
            show("mute on", st)
            check(st.muted, "muted")
            await send("mute", False)
            st = await get_state()
            show("mute off", st)
            check(not st.muted, "not muted")

            if args.preset:
                other = 1 - before.preset
                await send("preset", other)
                st = await get_state()
                show(f"preset {'AB'[other]}", st)
                check(st.preset == other, f"preset {'AB'[other]}")
                await send("preset", before.preset)
                st = await get_state()
                show(f"preset {'AB'[before.preset]}", st)
                check(st.preset == before.preset, f"preset {'AB'[before.preset]} again")
        finally:
            st = await get_state()
            if st.preset != before.preset:
                await send("preset", before.preset)
            st = await get_state()
            if st.volume != before.volume:
                await send("volume", before.volume)
            if (await get_state()).muted != before.muted:
                await send("mute", before.muted)
            after = await get_state()
            show("state after", after)
            same = (after.volume, after.muted, after.preset) == (before.volume, before.muted, before.preset)
            check(same, "put back as it was (master, mute, preset)")
        print(f"status poll: {(await c.read_status()).raw}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
