# SPDX-License-Identifier: Apache-2.0
"""Drives the chip through its pins: clock, host SPI, program loading."""
import pathlib
import re
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Lock

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "tools"))
import asm  # noqa: E402

PROGRAMS = pathlib.Path(__file__).parent.parent / "programs"
HALF_SCK = 4                        # host SPI at clk/8


class Bench:
    """Pins change on the falling clock edge, half a clock away from sampling."""

    def __init__(self, dut):
        self.dut = dut
        self.host = 0b010           # mosi, cs_n, sck
        self.ui = self.uio = 0
        self.port = Lock()          # tests may send and receive at the same time
        dut.board.value = 0
        for p in range(8):          # idle lines, whatever the test before this one left behind
            for name in ("ui", "dev", "dev2", "pull"):
                getattr(dut.pin[p], name).value = 1
            dut.pin[p].lag.value = dut.pin[p].rise.value = 0
        cocotb.start_soon(Clock(dut.clk, 16666, unit="ps").start(start_high=False))

    def pins(self, ui=None, uio=None):
        self.ui = self.ui if ui is None else ui & 0xf8
        self.uio = self.uio if uio is None else uio
        self.dut.ui_drv.value = self.ui | self.host
        self.dut.uio_drv.value = self.uio

    def outputs(self):
        d = self.dut
        return int(d.uo_out.value) & 0xfe, int(d.uio_out.value), int(d.uio_oe.value)

    async def reset(self):
        self.dut.ena.value = 1
        self.dut.rst_n.value = 0
        self.host = 0b010
        self.pins(0, 0)
        for _ in range(4):
            await FallingEdge(self.dut.clk)
        self.dut.rst_n.value = 1
        await FallingEdge(self.dut.clk)

    async def _sck(self, bits):
        self.host = bits
        self.pins()
        for _ in range(HALF_SCK):
            await FallingEdge(self.dut.clk)

    async def xfer(self, words):
        """One host SPI frame; returns the words read back."""
        async with self.port:
            out = []
            await self._sck(0b000)
            for w in words:
                got = 0
                for i in range(15, -1, -1):
                    bit = (w >> i & 1) << 2
                    await self._sck(bit)
                    got = got << 1 | int(self.dut.uo_out.value) & 1
                    await self._sck(bit | 1)
                out.append(got)
            await self._sck(0b000)
            await self._sck(0b010)
            return out

    async def write(self, space, lane, addr, words):
        await self.xfer([asm.header(1, space, lane, addr)] + list(words))

    async def read(self, space, lane, addr, n=1):
        return (await self.xfer([asm.header(0, space, lane, addr)] + [0] * n))[1:]

    async def put(self, lane, data):
        """Host to lane, waiting while its FIFO is full."""
        while data:
            room = 4 - ((await self.read(asm.FIFO, lane, 0x80))[0] >> 11 & 7)
            if room:
                await self.write(asm.FIFO, lane, 0, data[:room])
                data = data[room:]

    async def get(self, lane, n, tries=300):
        """n bytes from a lane."""
        out = []
        while len(out) < n:
            word = (await self.read(asm.FIFO, lane, 0))[0]
            if word >> 15:
                out.append(word & 0xff)
            tries -= 1
            assert tries, f"lane {lane} sent {out}, expected {n} bytes"
        return out

    async def start(self, name, **equ):
        """Reset, attach the board, load programs/<name>.s with .equ values replaced."""
        text = (PROGRAMS / f"{name}.s").read_text()
        for k, v in equ.items():
            text, n = re.subn(rf"(?m)^(\.equ\s+{k}\s+)\S+", rf"\g<1>{v}", text)
            assert n == 1, k
        self.dut.board.value = 1
        await self.reset()
        await self.load(asm.Program(text))

    async def load(self, program, start=True):
        for frame in program.frames(start):
            await self.write(*frame)
