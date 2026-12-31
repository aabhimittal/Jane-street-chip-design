# SPDX-License-Identifier: Apache-2.0
"""Uses nobody had in mind when the chip was designed, written after it was complete (commit 2811010).
src/ has not changed for them. That is the test of a programmable chip."""
import random

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

from harness import PROGRAMS, Bench      # puts tools/ on the path
import asm
import limit
from recorder import Recorder
from test_inline import crc8 as sensirion, spi_frame
from test_protocols import SpiDevice, bus, hexes

ROM = [0x28, 0x5a, 0x11, 0x92, 0x07, 0x00, 0x00]        # a DS18B20: family code and serial number


def crc8(data):
    """Maxim's CRC-8, as its application note 27 gives it."""
    crc = 0
    for byte in data:
        for i in range(8):
            crc = crc >> 1 ^ (0x8c if (crc ^ byte >> i) & 1 else 0)
    return crc


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def ws2812(dut):
    b = Bench(dut)
    await b.start("ws2812")
    rec = Recorder(dut, din=dut.pin[1].uo)
    await ClockCycles(dut.clk, 30)
    pixels = [(0x12, 0xa5, 0xff), (0x00, 0x80, 0x01), (0xfe, 0x00, 0x7f)]      # green, red, blue
    await b.put(0, [v for p in pixels for v in p])
    await Timer(400, unit="us")
    assert rec.decode("rgb_led_ws281x", "rgb", din="din") == [f"#{r:02x}{g:02x}{bl:02x}" for g, r, bl in pixels]
    # The data sheet's limits: high for 0.4 or 0.8 us, both +- 0.15 us
    runs = "".join("01"[v & 1] for v in rec.data).strip("0").split("0")
    highs = sorted({len(r) / 60 for r in runs if r})
    assert len(highs) == 2 and abs(highs[0] - 0.4) < 0.15 and abs(highs[1] - 0.8) < 0.15, highs


async def ds18b20(line, drive, rom):
    """Presence pulse and the READ ROM command, with the times of the data sheet."""
    async def low_for():
        await FallingEdge(line)
        start = get_sim_time("us")
        await RisingEdge(line)
        return get_sim_time("us") - start
    while True:
        if await low_for() < 480:
            continue
        await Timer(30, unit="us")
        drive.value = 0
        await Timer(100, unit="us")
        drive.value = 1
        command = 0
        for i in range(8):
            await FallingEdge(line)
            await Timer(30, unit="us")
            command |= int(line.value) << i
        if command != 0x33:
            continue
        for bit in "".join(f"{v:08b}"[::-1] for v in rom):
            await FallingEdge(line)
            if bit == "0":
                drive.value = 0
                await Timer(15, unit="us")              # data is only promised for 15 us
                drive.value = 1


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def onewire(dut):
    b = Bench(dut)
    await b.start("onewire")
    pin = dut.pin[0]
    await ClockCycles(dut.clk, 30)
    await b.put(0, [0])
    assert await b.get(0, 1) == [0x80], "nobody is there"
    rec = Recorder(dut, owr=pin.io)
    cocotb.start_soon(ds18b20(pin.io, pin.dev, ROM + [crc8(ROM)]))
    await b.put(0, [0])
    assert await b.get(0, 1) == [0x00], "the device is there"
    echo = []
    cocotb.start_soon(b.put(0, [9, 0x33] + [0xff] * 8))
    while len(echo) < 9:
        echo += await b.get(0, 1)
    assert echo == [0x33] + ROM + [crc8(ROM)]
    await Timer(100, unit="us")
    assert rec.decode("onewire_link:owr=owr,onewire_network", "text")[-1].lower() == \
        "rom: 0x" + "".join(f"{v:02x}" for v in reversed(ROM + [crc8(ROM)]))


@cocotb.test(timeout_time=12, timeout_unit="ms")
@cocotb.parametrize(hz=[1e6, 4.5e6])
async def spi_limit(dut, hz):
    """A reading can come out only within the limits, whatever goes in, with a checksum the controller accepts."""
    assert limit.limit(0x3b14, 0xbe40) == (PROGRAMS / "inline_spi_limit.s").read_text(), "run tools/limit.py again"
    r = random.Random(int(hz))
    pairs = [(0x3b14, 0xbe40), (0, 0xffff), (0x7fff, 0x8000), (0x1234, 0x1234)]
    pairs += [sorted((r.randrange(1 << 16), r.randrange(1 << 16))) for _ in range(2)]
    b = Bench(dut)
    dut.pin[4].ui.value = 0
    dut.pin[6].ui.value = 1
    await b.start("inline_spi_limit")
    lines = dict(sclk=dut.pin[4].ui, mosi=dut.pin[5].ui, cs=dut.pin[6].ui)
    sensor = SpiDevice(bus(dut, miso=dut.pin[3].ui, **lines), 0, [0] * 4)
    rec = Recorder(dut, clk=lines["sclk"], miso=dut.pin[1].uo, cs=lines["cs"])
    want = []
    for low, high in pairs:
        await b.load(asm.Program(limit.limit(low, high)))
        await ClockCycles(dut.clk, 20)
        edges = {max(low - 1, 0), low, min(low + 1, high), max(high - 1, low), high, min(high + 1, 0xffff), 0, 0xffff}
        for i, reading in enumerate(sorted(edges) + [r.randrange(1 << 16) for _ in range(3)]):
            old = [reading >> 8, reading & 255]
            new = list(min(max(reading, low), high).to_bytes(2, "big"))
            frame, flip = [0x5a] + old + [sensirion(old)], 1 << i % 8
            for command, damage, answer in ((0xe3, 0, [0x5a] + new + [sensirion(new)]), (0xe5, 0, frame),
                                            (0xe3, flip, [0x5a] + new + [sensirion(new) ^ flip])):
                sensor.replies = frame[:3] + [frame[3] ^ damage]
                got = await spi_frame(dut, [command, 0, 0, 0], hz)
                assert got == answer, f"{reading:#x} in {low:#x}..{high:#x}, command {command:#x}: {hexes(got)}"
                want += answer
    assert rec.decode("spi", "miso-data", clk="clk", miso="miso", cs="cs") == hexes(want)


class Flash:
    """An SPI flash as its data sheets describe it: it erases and programs only after a write enable."""
    def __init__(self, sck, cs, mosi):
        self.data, self.enabled, self.commands = 0x42, False, []
        self.bits = ""
        cocotb.start_soon(self._shift(sck, cs, mosi))
        cocotb.start_soon(self._execute(cs))

    async def _shift(self, sck, cs, mosi):
        while True:
            await RisingEdge(sck)
            if not int(cs.value):
                self.bits += str(int(mosi.value))

    async def _execute(self, cs):
        while True:
            await RisingEdge(cs)
            frame, self.bits = self.bits, ""
            if not frame or len(frame) % 8:
                continue
            op = int(frame[:8], 2)
            self.commands.append(op)
            if op in (0x06, 0x04):
                self.enabled = op == 0x06
            elif op in (0x02, 0x20, 0x52, 0xd8, 0xc7, 0x60):
                if self.enabled:
                    self.data = int(frame[-8:], 2) & self.data if op == 0x02 else 0xff
                self.enabled = False


@cocotb.test(timeout_time=12, timeout_unit="ms")
@cocotb.parametrize(hz=[1e6, 4.5e6])
async def flash_guard(dut, hz):
    """Erasing works on a flash wired straight to the controller, and never on the one behind the chip."""
    b = Bench(dut)
    sck, mosi, cs, out = dut.pin[4].ui, dut.pin[5].ui, dut.pin[6].ui, dut.pin[1].uo
    sck.value, cs.value = 0, 1
    await b.start("flash_guard")
    await ClockCycles(dut.clk, 50)
    bare, guarded = Flash(sck, cs, mosi), Flash(sck, cs, out)
    rec = Recorder(dut, clk=sck, mosi=out, miso=dut.pin[3].ui, cs=cs)
    for erase in ([0x20, 0, 0, 0], [0xd8, 0, 0, 0], [0xc7], [0x02, 0, 0, 0, 0]):
        bare.data = 0x42
        await spi_frame(dut, [0x06], hz)
        await spi_frame(dut, erase, hz)
        assert bare.data != 0x42, "the control: without the chip the data is gone"
        assert guarded.data == 0x42 and guarded.commands[-2:] == [0x04, erase[0]]
    await ClockCycles(dut.clk, 50)
    names = rec.decode("spi:clk=clk:mosi=mosi:miso=miso:cs=cs,spiflash", "commands")
    assert not any("WREN" in n or "Write enable" in n for n in names), names
    assert sum("WRDI" in n or "Write disable" in n for n in names) == 4, names
    bare.commands.clear(), guarded.commands.clear()
    for op in range(256):
        await spi_frame(dut, [op], hz)
    assert bare.commands == list(range(256))
    assert guarded.commands == [{0x06: 0x04, 0x07: 0x05}.get(op, op) for op in range(256)], "nothing else changes"
    await spi_frame(dut, [0x03, 0x06, 0x06, 0x06, 0x06], hz)
    assert guarded.commands[-1] == 0x03


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def flash_guard_whole_frame(dut):
    """Only the command byte is ever looked at: the same value in an address or in data passes, also cut short."""
    b = Bench(dut)
    sck, cs = dut.pin[4].ui, dut.pin[6].ui
    sck.value, cs.value = 0, 1
    await b.start("flash_guard")
    await ClockCycles(dut.clk, 50)
    seen = []

    async def watch():
        while True:
            await RisingEdge(sck)
            seen.append(int(dut.pin[1].uo.value))
    cocotb.start_soon(watch())
    for words, bits in (([0x03, 6, 6, 6, 6], None), ([0x02, 7, 6, 0, 6], None), ([0x06], 7), ([0x9f, 6], 12), ([0x0b, 6], None)):
        seen.clear()
        await spi_frame(dut, words, 4e6, bits)
        want = [int(c) for c in "".join(f"{w:08b}" for w in words)[:bits]]
        if words[0] == 6:
            want[6] = 0
        assert seen == want, (words, bits)
