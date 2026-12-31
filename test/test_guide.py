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


def steady(data, clock, line, before, after, edge=(0, 1)):
    """The data sheet rule: the line does not change this many clocks before and after each such edge of the clock."""
    c, d = ([v >> i & 1 for v in data] for i in (clock, line))
    return all(len(set(d[t - before:t + after])) == 1 for t in range(before, len(c)) if (c[t - 1], c[t]) == edge)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def mdio(dut):
    """Management of an Ethernet PHY, IEEE 802.3 clause 22: three register writes."""
    rec = await record(dut, "mdio", [1, 0, 0x12, 0x34, 31, 21, 0xff, 0, 5, 2, 0xa5, 0x5a], 200,
                       mdio=dut.pin[1].uo, mdc=dut.pin[2].uo)
    got = [v for v in rec.decode("mdio", "decode", mdc="mdc", mdio="mdio") if v.startswith("WRITE")]
    assert got == ["WRITE: 1234 PHYAD: 01 REGAD: 00", "WRITE: FF00 PHYAD: 31 REGAD: 21", "WRITE: A55A PHYAD: 05 REGAD: 02"], got
    assert steady(rec.data, 1, 0, 6, 6), "data changes near a rising clock"


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def ps2(dut):
    """The device side of a PS/2 keyboard. The released sigrok reads only the first byte of a recording correctly."""
    for key in (0x1c, 0xf0, 0, 0xff, 0x01):
        rec = await record(dut, "ps2", [key, 0x5a], 2200, dat=dut.pin[1].uo, clk=dut.pin[2].uo)
        assert rec.decode("ps2", "word", clk="clk", data="dat")[0] == f"Data: {key:02x}"
        assert rec.decode("ps2", "parity-ok", clk="clk", data="dat"), f"parity of {key:02x}"
        assert steady(rec.data, 1, 0, 300, 300, (1, 0)), "data changes near a falling clock"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def i2s(dut):
    """Digital audio without gaps, 16 bits, left and right."""
    samples = [0x12, 0x34, 0xab, 0xcd, 0x80, 0x01, 0x7f, 0xfe, 0xff, 0, 0, 0xff]
    rec = await record(dut, "i2s", samples, 200, sd=dut.pin[1].uo, sck=dut.pin[2].uo, ws=dut.pin[3].uo)
    read = lambda row: rec.decode("i2s", row, sck="sck", ws="ws", sd="sd")
    assert [int(v.split(": ")[1], 16) for v in read("left")] == [0x1234, 0x8001, 0xff00]
    assert [int(v.split(": ")[1], 16) for v in read("right")] == [0xabcd, 0x7ffe, 0x00ff]
    assert steady(rec.data, 1, 0, 6, 6) and steady(rec.data, 1, 2, 6, 6), "data changes near a rising clock"
