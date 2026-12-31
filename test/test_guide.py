# SPDX-License-Identifier: Apache-2.0
"""Is docs/isa.md enough to program the chip? The programs in programs/by_ai come from AI models that saw the guide and
two examples, but neither the hardware nor the model nor these tests. sigrok and the limits of each standard judge them."""
import cocotb
from cocotb.triggers import ClockCycles

from harness import Bench
from recorder import Recorder


def runs(data, bit):
    """[level, length in us] of one recorded line, without its first and last level."""
    out = []
    for v in data:
        if not out or out[-1][0] != v >> bit & 1:
            out.append([v >> bit & 1, 0])
        out[-1][1] += 1 / 60
    return out[1:-1]


async def record(dut, name, data, us, **nets):
    b = Bench(dut)
    await b.start(f"by_ai/{name}")
    rec = Recorder(dut, **nets)
    await ClockCycles(dut.clk, 60)
    sending = cocotb.start_soon(b.put(0, data))
    await ClockCycles(dut.clk, us * 60)
    assert sending.done(), "the program does not take all bytes"
    return rec


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def dmx512(dut):
    """Stage lighting, E1.11: two packets of a start code and three channels."""
    rec = await record(dut, "dmx512", [0, 0x55, 0, 0xaa, 0, 7, 0x80, 254], 800, tx=dut.pin[1].uo)
    # sigrok's UART decoder: its DMX512 decoder differs between versions, and the released one needs 512 channels
    got = rec.decode("uart", "rx-data", rx="tx", baudrate=250000, stop_bits="2.0")
    assert got == ["00", "00", "55", "00", "AA", "00", "00", "07", "80", "FE"], got        # a break reads as 00
    levels = runs(rec.data, 0)
    breaks = [i for i, (v, n) in enumerate(levels) if not v and n > 60]
    assert len(breaks) == 2 and all(levels[i][1] >= 92 and levels[i + 1][1] >= 12 for i in breaks), levels
