# SPDX-License-Identifier: Apache-2.0
"""Lockstep: every output of the chip equals the reference model on every clock."""
import os
import random
import sys

import cocotb
from cocotb.triggers import FallingEdge

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model  # noqa: E402
from harness import Bench  # noqa: E402

SEEDS = int(os.environ.get("SEEDS", "12"))
FIRST = int(os.environ.get("FIRST", "0"))
CLOCKS = 700


class Rand:
    """A random but loadable program: legal encodings, arbitrary meaning."""

    def __init__(self, r):
        self.lanes, self.pins = {}, {}
        for n in range(8):
            lane = type("L", (), {})()
            short = r.random() < 0.8
            t = [r.randrange(1, 8) if short else r.randrange(2, 40) for _ in "ab"]
            flags = sum(1 << b for b in range(36, 59) if r.random() < (0.25 if b < 56 else 0.1))
            sel = [r.randrange(16) for _ in "abe"]
            poly = (r.getrandbits(16) | 1) << r.choice((0, 16)) | r.getrandbits(32) * r.randrange(2)
            lane.cfg = (t[0] | sel[0] << 12 | t[1] << 16 | sel[1] << 28 | sel[2] << 32 | flags
                        | (poly >> 16 & 0xffff) << 64 | (poly & 0xffff) << 80)
            size = r.randrange(6, 40)
            lane.words = [self.word(r, size) for _ in range(size - 1)] + [0x3000]
            self.lanes[n] = lane
        for p in range(15):
            self.pins[p] = (r.randrange(8) << 2 | r.randrange(3), 1 if p < 7 else r.randrange(1, 4))

    @staticmethod
    def word(r, size):
        k = r.random()
        if k < 0.5:
            return 0x8000 | r.randrange(1, 9) << 10 | r.getrandbits(10)
        if k < 0.52:
            return 0x1180 | r.randrange(5) << 9         # delay 0
        if k < 0.62:                                    # waits always time out
            return 0x1000 | r.randrange(5) << 9 | r.randrange(4) << 7 | r.getrandbits(1) << 6 | r.randrange(1, 4)
        if k < 0.72:
            return 0x2000 | r.getrandbits(12)
        if k < 0.80:
            return 0x3000 | r.randrange(16) << 8 | r.randrange(size)
        if k < 0.86:
            return 0x4000 | r.randrange(5) << 9 | r.getrandbits(9)
        if k < 0.94:
            return 0x5000 | r.randrange(5) << 9 | r.randrange(5) << 6 | r.getrandbits(2) << 4 | (r.random() < .8) << 3
        if k < 0.98:
            return 0x6000 | r.randrange(4) << 10 | r.getrandbits(10)
        return 0x7000 | r.choice((0, 0, 1, 1)) << 8 | r.randrange(size)

    def frames(self, start=True):
        import asm
        p = asm.Program("")
        p.lanes, p.pins = self.lanes, self.pins
        return p.frames(start)

    def run_mask(self):
        return 0xff


def state(l):
    """Same order as state[] in tb.v."""
    v = 0
    for x, w in ((l.pc, 8), (l.link, 8), (l.sr, 8), (l.rx, 8), (l.ry, 8), (l.crc, 32), (l.eq, 1), (l.ne, 1),
                 (l.to, 1), (l.d, 1), (l.c, 1), (l.x, 1), (l.oe, 1), (l.fl, 1), (l.edit[0], 1), (l.edit[1], 1),
                 (l.inbit, 1), (l.owned, 1)):
        v = v << w | int(x)
    return v


@cocotb.test(skip=os.environ.get("GATES") == "yes")
async def lockstep_random(dut):
    bench = Bench(dut)
    await bench.reset()
    for seed in range(FIRST, FIRST + SEEDS):
        r = random.Random(seed)
        await bench.reset()
        prog = Rand(r)
        await bench.load(prog, start=False)
        chip = model.Chip(prog)
        rate = r.choice((0.02, 0.1, 0.4))
        pins = [r.getrandbits(5), r.getrandbits(8)]
        bench.pins(ui=pins[0] << 3, uio=pins[1])
        for _ in range(4):                               # fill the synchronisers
            await FallingEdge(dut.clk)
            chip.step(pins[0] << 3, pins[1], 0)
        for i, lane in enumerate(chip.lanes):            # who pulled a shared line low first, while loading
            u = dut.user_project.lanes[i].g.u
            lane.mute, lane.mcount, lane.d = int(u.mute.value), int(u.mcnt.value), int(u.d.value)
        run = 0
        for t in range(CLOCKS):
            if t == 3:
                dut.user_project.run.value = run = 0xff
            if r.random() < rate:
                pins[0] ^= 1 << r.randrange(5)
            if r.random() < rate:
                pins[1] ^= 1 << r.randrange(8)
            bench.pins(ui=pins[0] << 3, uio=pins[1])
            await FallingEdge(dut.clk)
            chip.step(pins[0] << 3, pins[1], run)
            assert bench.outputs() == chip.outputs(), f"seed {seed} clock {t}: pins"
            for i, lane in enumerate(chip.lanes):        # shared by chip and model, so compare can't see it
                assert not (lane.inbit and not lane.ext and lane.cell == "park"), f"seed {seed} clock {t}: lane {i} hangs"
            got, want = int(dut.states.value), sum(state(lane) << 84 * i for i, lane in enumerate(chip.lanes))
            assert got == want, f"seed {seed} clock {t}: state differs in bits {got ^ want:x}"
