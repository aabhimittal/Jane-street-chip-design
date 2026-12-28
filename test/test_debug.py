# SPDX-License-Identifier: Apache-2.0
"""JTAG and SWD adapters against small target models written from the specifications, read back by sigrok."""
import os
import re
import sys

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Bench  # noqa: E402
from recorder import Recorder  # noqa: E402

# IEEE 1149.1 TAP states: name -> (next on TMS=0, next on TMS=1)
TAP = dict(reset=("idle", "reset"), idle=("idle", "seldr"),
           seldr=("capdr", "selir"), capdr=("shdr", "ex1dr"), shdr=("shdr", "ex1dr"), ex1dr=("paudr", "upddr"),
           paudr=("paudr", "ex2dr"), ex2dr=("shdr", "upddr"), upddr=("idle", "seldr"),
           selir=("capir", "reset"), capir=("shir", "ex1ir"), shir=("shir", "ex1ir"), ex1ir=("pauir", "updir"),
           pauir=("pauir", "ex2ir"), ex2ir=("shir", "updir"), updir=("idle", "seldr"))
IDCODE = 0x4ba00477


class Tap:
    """4-bit IR: 0xE is IDCODE (also after reset), 0xA a 32-bit register, anything else BYPASS."""

    def __init__(self, tck, tms, tdi, tdo):
        self.state, self.ir, self.sh, self.n, self.data = "reset", 0xe, 0, 1, 0
        self.pins = tck, tms, tdi, tdo
        cocotb.start_soon(self.run())

    async def run(self):
        tck, tms, tdi, tdo = self.pins
        while True:
            await RisingEdge(tck)
            m, i = int(tms.value), int(tdi.value)
            if self.state == "capdr":
                self.sh, self.n = {0xe: (IDCODE, 32), 0xa: (self.data, 32)}.get(self.ir, (0, 1))
            elif self.state == "capir":
                self.sh, self.n = 1, 4
            elif self.state in ("shdr", "shir"):
                self.sh = self.sh >> 1 | i << self.n - 1
            self.state = TAP[self.state][m]
            if self.state == "reset":
                self.ir = 0xe
            await FallingEdge(tck)
            if self.state == "updir":
                self.ir = self.sh
            elif self.state == "upddr" and self.ir == 0xa:
                self.data = self.sh
            tdo.value = self.sh & 1 if self.state in ("shdr", "shir") else 1


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def jtag(dut):
    b = Bench(dut)
    await b.start("jtag")
    pins = dict(tck=dut.pin[0].io, tms=dut.pin[2].uo, tdi=dut.pin[1].uo, tdo=dut.pin[3].ui)
    rec = Recorder(dut, **pins)
    tap = Tap(*pins.values())
    await ClockCycles(dut.clk, 50)

    async def clock(tms, tdi):
        """Any number of TCK cycles, padded with TMS=0 to whole bytes. Returns TDO bits."""
        pad = -len(tms) % 8
        tms, tdi, out = tms + [0] * pad, tdi + [0] * pad, []
        byte = lambda v: sum(x << i for i, x in enumerate(v))
        for k in range(0, len(tms), 8):
            await b.put(1, [byte(tms[k:k + 8])])
            await b.put(0, [byte(tdi[k:k + 8])])
            out += [v >> i & 1 for v in await b.get(0, 1) for i in range(8)]
        return out

    async def shift(value, n, ir=False):
        """From idle through one register and back to idle."""
        pre = [1, 1, 0, 0] if ir else [1, 0, 0]
        out = await clock(pre + [0] * (n - 1) + [1, 1, 0],
                          [0] * len(pre) + [value >> i & 1 for i in range(n)] + [0, 0])
        return sum(v << i for i, v in enumerate(out[len(pre):len(pre) + n]))
    await clock([1] * 5 + [0], [0] * 6)
    assert await shift(0, 32) == IDCODE
    assert await shift(0xa, 4, ir=True) == 1
    await shift(0xdeadbeef, 32)
    assert tap.data == 0xdeadbeef
    assert await shift(0x12345678, 32) == 0xdeadbeef
    await shift(0xf, 4, ir=True)
    assert await shift(0b1011, 4) == 0b0110, "bypass delays by one bit"
    seen = rec.decode("jtag", "bitstring-tdo", tck="tck", tms="tms", tdi="tdi", tdo="tdo")
    assert [re.search(r"\((.*)\)", s)[1] for s in seen] == ["0x4ba00477", "0x1", "0x0", "0xdeadbeef", "0x1", "0x6"]


class Target:
    """SWD debug port with DPIDR (read, address 0) and one writable register (address 4)."""

    def __init__(self, clk, io, drive):
        self.clk, self.io, self.drive, self.reg = clk, io, drive, 0x11223344
        self.ack, self.flip = 1, 0
        cocotb.start_soon(self.run())

    async def bit(self):
        await RisingEdge(self.clk)
        return int(self.io.value)

    async def send(self, value, n):
        for i in range(n):              # the target changes the line after a rising edge
            self.drive.value = value >> i & 1
            await RisingEdge(self.clk)

    async def run(self):
        seen = ""                       # a combined port starts in JTAG mode: 0xE79E, then a line reset, wakes SWD
        while not re.search("0111100111100111" + "1" * 50 + "1*0$", seen):
            seen += str(await self.bit())
        while True:
            if not await self.bit():
                continue
            req = [await self.bit() for _ in range(7)]          # APnDP RnW A2 A3 parity stop park
            assert (sum(req[:4]) + req[4]) % 2 == 0 and req[5:] == [0, 1], f"bad request {req}"
            await RisingEdge(self.clk)                          # turnaround
            await self.send(self.ack, 3)
            if self.ack == 1 and req[1]:
                data = self.reg if req[2] else 0x2ba01477
                await self.send(data, 32)
                await self.send(bin(data).count("1") % 2 ^ self.flip, 1)
            self.drive.value = 1
            await RisingEdge(self.clk)                          # turnaround
            if self.ack == 1 and not req[1]:
                bits = [await self.bit() for _ in range(33)]
                assert sum(bits) % 2 == 0, "write parity"
                self.reg = sum(x << i for i, x in enumerate(bits[:32]))


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def swd(dut):
    b = Bench(dut)
    await b.start("swd")
    clk, io = dut.pin[1].uo, dut.pin[0]
    rec = Recorder(dut, swclk=clk, swdio=io.io)
    target = Target(clk, io.io, io.dev)

    async def raw(data):
        for v in data:
            await b.put(0, [0, v])
    await raw([0xff] * 7 + [0x9e, 0xe7] + [0xff] * 7 + [0])
    await b.put(0, [0xa5])                                      # read DPIDR
    assert await b.get(0, 6) == [0x20, 0x77, 0x14, 0xa0, 0x2b, 0]
    await b.put(0, [0xa9])                                      # write address 4
    assert await b.get(0, 1) == [0x20]
    await b.put(0, [0xef, 0xbe, 0xad, 0xde])
    await raw([0])
    await b.put(0, [0x8d])                                      # read it back
    assert await b.get(0, 6) == [0x20, 0xef, 0xbe, 0xad, 0xde, 0]
    assert target.reg == 0xdeadbeef
    target.flip = 1
    await b.put(0, [0x8d])
    assert (await b.get(0, 6))[5] == 1, "wrong parity must be reported"
    target.flip, target.ack = 0, 2
    await b.put(0, [0x8d])
    assert await b.get(0, 1) == [0x40], "WAIT"
    await raw([0])
    await ClockCycles(dut.clk, 400)
    assert rec.decode("swd", "read:write:ack:data:parity", swclk="swclk", swdio="swdio") == [
        "IDCODE", "OK", "0x2ba01477", "W CTRL/STAT", "OK", "0xdeadbeef", "R CTRL/STAT", "OK", "0xdeadbeef",
        "R CTRL/STAT", "OK", "0xdeadbeef", "01", "R CTRL/STAT", "WAIT"]
