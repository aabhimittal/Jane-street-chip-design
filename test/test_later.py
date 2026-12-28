# SPDX-License-Identifier: Apache-2.0
"""Protocols nobody had in mind when the chip was designed, written after its layout was final (commit 2811010).
src/ has not changed for them. That is the test of a programmable chip."""
import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

from harness import Bench
from recorder import Recorder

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
