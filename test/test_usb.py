# SPDX-License-Identifier: Apache-2.0
"""Low-speed USB endpoint: tokens built here from the specification, answers judged by sigrok's decoder."""
import os
import sys

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, First, Timer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Bench  # noqa: E402
from recorder import Recorder  # noqa: E402

BIT = 2000 / 3                      # ns


def crc(bits, width, poly):
    r = (1 << width) - 1
    for b in bits:
        r = (r << 1 ^ (poly if r >> width - 1 ^ b else 0)) & (1 << width) - 1
    return [(r >> i & 1) ^ 1 for i in range(width - 1, -1, -1)]


def lsb(value, n):
    return [value >> i & 1 for i in range(n)]


def token(pid, addr, ep):
    body = lsb(addr, 7) + lsb(ep, 4)
    return lsb(pid, 8) + body + crc(body, 5, 0x05)


# worked examples from the USB-IF paper on CRCs, then the values in the example program
assert token(0x2d, 0x15, 0xe)[19:] == [1, 0, 1, 1, 1] and token(0x69, 0x3a, 0xa)[19:] == [1, 1, 1, 0, 0]
assert token(0x69, 5, 1)[8:] == lsb(0x85, 8) + lsb(0x60, 8), "TOKEN_LO and TOKEN_HI"


class Host:
    def __init__(self, dut):
        self.dm, self.dp = dut.pin[0], dut.pin[1]
        self.dut = dut
        self.lines(1, 0)

    def lines(self, dm, dp):
        # The host's 0 on D- is strong. D+ goes through the resistor, which is low at idle as on a real bus,
        # so a clash there would not show as X: send() checks that the chip keeps off both lines.
        self.dm.dev.value, self.dp.pull.value = dm, dp

    async def send(self, bits, ppm=0):
        """SYNC, bits with stuffing, end of packet."""
        t = round(BIT * (1 + ppm / 1e6), 1)
        level, ones = 1, 0
        for b in lsb(0x80, 8) + bits:
            for x in ([b, 0] if b and ones == 5 else [b]):
                ones = ones + 1 if x else 0
                level ^= 1 - x
                self.lines(level, 1 - level)
                await Timer(t, unit="ns", round_mode="round")
                assert int(self.dut.uio_oe.value) & 3 == 0, "the chip talks while the host does"
        self.lines(0, 0)
        await Timer(2 * t, unit="ns", round_mode="round")
        self.lines(1, 0)

    async def answer(self):
        """Waits for the end of the device's packet. False if it stays silent for 8 bit times."""
        start = FallingEdge(self.dm.io)
        if await First(start, Timer(8 * BIT, unit="ns", round_mode="round")) is not start:
            return False
        low = 0
        while low < 60:
            await FallingEdge(self.dut.clk)
            low = low + 1 if (int(self.dm.io.value), int(self.dp.io.value)) == (0, 0) else 0
        await Timer(3 * BIT, unit="ns", round_mode="round")
        return True


REPORTS = [[0, 0, 0, 0], [1, 2, 3, 4], [0xff] * 8, [0x3f], [0x80, 0x7e, 0xfc]]


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(ppm=[-15000, 0, 15000])
async def usb_in(dut, ppm):
    """Reports, NAKs, a lost handshake, other traffic, over the full clock tolerance of a low-speed host."""
    b = Bench(dut)
    await b.start("usb_ls_in")
    host = Host(dut)
    rec = Recorder(dut, dp=dut.pin[1].io, dm=dut.pin[0].io)
    await Timer(12 * BIT, unit="ns", round_mode="round")
    ours = token(0x69, 5, 1)
    want, pid = [], [0xc3, 0x4b]

    async def ask(bits):
        await host.send(bits, ppm)
        got = await host.answer()
        return got
    assert await ask(ours)
    want += ["NAK"]
    await Timer(12 * BIT, unit="ns", round_mode="round")
    for n, report in enumerate(REPORTS):
        for heard in ((0, 1) if n == 1 else (1,)):              # the second report's handshake gets lost once
            put = cocotb.start_soon(b.put(0, [pid[n % 2], len(report) - 1] + report))
            await ClockCycles(dut.clk, 1200)
            assert not await ask(token(0x69, 6, 1)), "another address"
            await Timer(12 * BIT, unit="ns", round_mode="round")
            assert await ask(ours)
            await put
            if heard:
                await host.send(lsb(0xd2, 8), ppm)
            assert await b.get(0, 1) == [heard]
            want += [f"DATA{n % 2} [ " + " ".join(f"{v:02X}" for v in report) + " ]"] + ["ACK"] * heard
            await Timer(12 * BIT, unit="ns", round_mode="round")
    decode = lambda what: rec.decode("usb_signalling:signalling=low-speed:dp=dp:dm=dm,usb_packet:signalling=low-speed", what)
    assert decode("crc16-err") == decode("crc5-err") == decode("sync-err") == decode("packet-invalid") == []
    seen = decode("packet-nak:packet-data0:packet-data1:packet-ack")
    assert seen == want
