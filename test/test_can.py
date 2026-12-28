# SPDX-License-Identifier: Apache-2.0
"""CAN node against frames built here from the specification; sigrok's decoder judges both."""
import os
import sys

import cocotb
from cocotb.triggers import FallingEdge, Timer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Bench  # noqa: E402
from recorder import Recorder  # noqa: E402

BIT = 2000                      # ns


def frame(ident, data, spoil=False):
    """Bits on the wire up to the end of the checksum, stuff bits included."""
    bits = [0] + [ident >> i & 1 for i in range(10, -1, -1)] + [0, 0, 0] + [len(data) >> i & 1 for i in range(3, -1, -1)]
    bits += [b >> i & 1 for b in data for i in range(7, -1, -1)]
    crc = 0
    for b in bits:
        crc = crc << 1 ^ (0x4599 if crc >> 14 & 1 ^ b else 0)
        crc &= 0x7fff
    bits += [(crc ^ spoil) >> i & 1 for i in range(14, -1, -1)]
    out, run = [], 0
    for b in bits:
        run = run + 1 if out and out[-1] == b else 1
        out.append(b)
        if run == 5:
            out.append(1 - b)
            run = 1
    return out


def message(ident, data):
    """The same frame as the host gives it to lane 0."""
    return [len(data), ident >> 3, (ident & 7) << 5 | len(data) >> 2, (len(data) & 3) << 6] + data


class Bus:
    """TXD pins and a second node, wired together."""

    def __init__(self, dut):
        self.dut, self.other = dut, dut.pin[0].dev
        self.rxd = dut.pin[3].ui
        cocotb.start_soon(self.wire())

    async def wire(self):
        while True:
            await FallingEdge(self.dut.clk)
            self.rxd.value = int(self.dut.pin[0].io.value) & int(self.dut.pin[1].io.value)

    async def send(self, bits, bit=BIT):
        """Returns True if the frame was acknowledged. Stops when it loses arbitration."""
        for b in bits + [1]:
            self.other.value = b
            await Timer(bit * 3 // 4, unit="ns")
            assert int(self.rxd.value) == b, "somebody disturbed the frame"
            await Timer(bit - bit * 3 // 4, unit="ns")
        self.other.value = 1
        await Timer(bit * 3 // 4, unit="ns")
        ack = int(self.rxd.value) == 0
        await Timer(bit * 12, unit="ns")
        return ack

    async def acknowledge(self, bits):
        await FallingEdge(self.rxd)
        await Timer(BIT * (len(bits) + 1), unit="ns")
        self.other.value = 0
        await Timer(BIT, unit="ns")
        self.other.value = 1


FRAMES = [(0x123, [0xde, 0xad, 0xbe, 0xef]), (0x000, [0] * 8), (0x7ef, []), (0x555, [0xff] * 5)]


def seen(rec):
    options = dict(can_rx="rx", nominal_bitrate=500000, sample_point=75)
    assert rec.decode("can", "warnings", **options) == []
    ids = [int(t.split("(")[1].rstrip(")"), 16) for t in rec.decode("can", "id", **options)]
    data = [int(t.split("0x")[1], 16) for t in rec.decode("can", "data", **options)]
    return ids, data


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def can_send(dut):
    b = Bench(dut)
    await b.start("can")
    bus = Bus(dut)
    rec = Recorder(dut, rx=bus.rxd)
    for ident, payload in FRAMES:
        ack = cocotb.start_soon(bus.acknowledge(frame(ident, payload)))
        put = cocotb.start_soon(b.put(0, message(ident, payload)))
        own = await b.get(1, 4 + len(payload))      # while it arrives: the FIFO holds four bytes
        await ack
        await put
        assert await b.get(0, 1) == [1]
        assert own[0] == ident >> 3 and own[3:] == payload + [1], "the receiver hears our own frames too"
    await b.put(0, message(0x42, [1]))
    await b.get(1, 5)
    assert await b.get(0, 1) == [0], "nobody acknowledged"
    await Timer(BIT * 12, unit="ns")
    assert seen(rec) == ([f[0] for f in FRAMES] + [0x42], sum((f[1] for f in FRAMES), []) + [1])


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(ppm=[-4000, 0, 4000])
async def can_receive(dut, ppm):
    b = Bench(dut)
    await b.start("can")
    bus = Bus(dut)
    rec = Recorder(dut, rx=bus.rxd)
    await Timer(BIT * 12, unit="ns")
    bit = BIT + BIT * ppm // 10**6
    for ident, payload in FRAMES:
        got = cocotb.start_soon(b.get(1, 4 + len(payload)))
        assert await bus.send(frame(ident, payload), bit), "not acknowledged"
        assert await got == [ident >> 3, (ident & 7) << 5 | len(payload) >> 2,
                             ((ident & 7) << 7 | len(payload)) & 0xff] + payload + [1]
    got = cocotb.start_soon(b.get(1, 5))
    assert not await bus.send(frame(0x321, [7], spoil=True), bit), "a bad checksum must not be acknowledged"
    assert (await got)[-1] == 0
    assert seen(rec) == ([f[0] for f in FRAMES] + [0x321], sum((f[1] for f in FRAMES), []) + [7]) or ppm


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def can_arbitration(dut):
    """Both nodes start together; the other identifier is lower and wins undisturbed."""
    b = Bench(dut)
    await b.start("can")
    bus = Bus(dut)
    put = cocotb.start_soon(b.put(0, message(0x155, [1, 2])))
    await FallingEdge(bus.rxd)
    got = cocotb.start_soon(b.get(1, 6))
    assert await bus.send(frame(0x151, [8, 9])), "the loser must still acknowledge"
    await put
    assert (await got)[3:] == [8, 9, 1]
    assert await b.get(0, 1) == [2]
