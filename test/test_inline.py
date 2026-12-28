# SPDX-License-Identifier: Apache-2.0
"""The chip inside a live bus: one reading changes in flight and the checksum stays valid."""
import os
import sys

import cocotb
from cocotb.triggers import ClockCycles, Timer
from cocotbext.i2c import I2cMaster, I2cMemory
from cocotbext.uart import UartSink, UartSource

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Bench  # noqa: E402
from recorder import Recorder  # noqa: E402
from test_protocols import SpiDevice, bus, hexes  # noqa: E402


def crc8(data):
    """Sensirion CRC-8."""
    r = 0xff
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = (r << 1 ^ (0x31 if r & 0x80 else 0)) & 0xff
    return r


def crc16(data):
    """Modbus CRC-16, as sent: low byte first."""
    r = 0xffff
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = r >> 1 ^ (0xa001 if r & 1 else 0)
    return [r & 0xff, r >> 8]


# published examples: SHT3x datasheet; Modbus frame 01 04 02 FF FF B8 80
assert crc8([0xbe, 0xef]) == 0x92 and crc16([1, 4, 2, 0xff, 0xff]) == [0xb8, 0x80]

READINGS = [[0x00, 0x00], [0xff, 0xff], [0x12, 0x34], [0x65, 0x4a], [0x80, 0x01]]
NEW = [0x12, 0x34]                          # what the example programs put in


async def spi_frame(dut, words, hz, limit=None):
    """SPI mode 0 frame with no pause between bytes (cocotbext's master pauses). limit: stop after so many bits."""
    half, got = round(5e8 / hz, 1), 0
    bits = "".join(f"{w:08b}" for w in words)[:limit]
    dut.pin[6].ui.value = 0
    for bit in bits:
        dut.pin[5].ui.value = int(bit)
        await Timer(half, unit="ns", round_mode="round")
        dut.pin[4].ui.value = 1
        got = got << 1 | int(dut.pin[1].uo.value)
        await Timer(half, unit="ns", round_mode="round")
        dut.pin[4].ui.value = 0
    await Timer(half, unit="ns", round_mode="round")
    dut.pin[6].ui.value = 1
    await Timer(500, unit="ns")
    return list(got.to_bytes(len(words), "big"))


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(hz=[1e6, 4.5e6])
async def spi_sensor(dut, hz):
    b = Bench(dut)
    dut.pin[4].ui.value = 0
    dut.pin[6].ui.value = 1
    await b.start("inline_spi_sensor")
    lines = dict(sclk=dut.pin[4].ui, mosi=dut.pin[5].ui, cs=dut.pin[6].ui)
    await ClockCycles(dut.clk, 100)
    rec = Recorder(dut, clk=lines["sclk"], miso=dut.pin[1].uo, cs=lines["cs"])
    sensor = SpiDevice(bus(dut, miso=dut.pin[3].ui, **lines), 0, [0] * 4)
    await ClockCycles(dut.clk, 10)

    async def read(command, answer):
        sensor.replies = answer
        return await spi_frame(dut, [command, 0, 0, 0], hz)
    want = []
    for old in READINGS:
        frame = [0x5a] + old + [crc8(old)]
        assert await read(0xe3, frame) == [0x5a] + NEW + [crc8(NEW)]
        assert await read(0xe5, frame) == frame, "another command must pass unchanged"
        got = await read(0xe3, frame[:3] + [frame[3] ^ 0x10])
        assert got[3] == crc8(NEW) ^ 0x10, "an upstream error must stay visible"
        want += [0x5a] + NEW + [crc8(NEW)] + frame + got
    assert rec.decode("spi", "miso-data", clk="clk", miso="miso", cs="cs") == hexes(want)


@cocotb.test(timeout_time=12, timeout_unit="ms")
@cocotb.parametrize(bus=[(400e3, 0, 0, 20), (400e3, 300, 200, 20), (400e3, 900, 100, 9), (100e3, 300, 1000, 63)])
async def i2c_sensor(dut, bus):
    """At the speeds of the standard, with sensors that answer late and wires that rise slowly."""
    hz, lag, rise, patience = bus
    b = Bench(dut)
    await b.start("inline_i2c_sensor", RISE=patience)
    ctl, scl, dev = dut.pin[0], dut.pin[1], dut.pin[2]
    dev.lag.value, ctl.rise.value, dev.rise.value = lag, rise, rise
    rec = Recorder(dut, sda=ctl.io, scl=scl.io)
    master = I2cMaster(sda=ctl.io, sda_o=ctl.dev, scl=scl.io, scl_o=scl.dev, speed=2 * hz)     # this model's clock runs at half the speed given
    # the models never stretch the clock here; their unused SCL outputs go to an unconnected pin
    sensor = I2cMemory(sda=dev.io, sda_o=dev.dev, scl=scl.io, scl_o=dut.pin[7].dev, addr=0x44, size=256)
    other = I2cMemory(sda=dev.io, sda_o=dev.dev2, scl=scl.io, scl_o=dut.pin[7].dev, addr=0x45, size=256)
    want = []
    for old in READINGS[:3]:
        frame = old + [crc8(old)]
        sensor.write_mem(0, bytes(frame))
        other.write_mem(0, bytes(frame))
        await master.write(0x44, b"\x00")           # a write passes: sets the read position
        assert list(await master.read(0x44, 3)) == NEW + [crc8(NEW)]
        await master.send_stop()                    # the memory model loses a START right after a read
        await master.write(0x45, b"\x00")
        assert list(await master.read(0x45, 3)) == frame, "another device must pass unchanged"
        await master.send_stop()
        want += NEW + [crc8(NEW)] + frame
    await Timer(20, unit="us")
    assert rec.decode("i2c", "data-read", scl="scl", sda="sda") == [f"Data read: {v:02X}" for v in want]


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(rise=[0, 300, 1000])
async def i2c_no_echo(dut, rise):
    """Pulses of any width on either side of the cut line die out: the two directions never feed each other."""
    b = Bench(dut)
    await b.start("inline_i2c_sensor", RISE=-(-rise // 16) + 3)
    dut.pin[0].rise.value = dut.pin[2].rise.value = rise
    for width in list(range(1, 12)) + [22, 23, 24, 25, 26, 62, 63, 64, 65, 66, 200]:
        for side, far in ((0, 2), (2, 0)):
            dut.pin[side].dev.value = 0
            await ClockCycles(dut.clk, width)
            dut.pin[side].dev.value = 1
            await ClockCycles(dut.clk, width + 80 + rise // 8)
            for _ in range(20):
                await ClockCycles(dut.clk, 1)
                assert (dut.pin[side].io.value, dut.pin[far].io.value) == (1, 1), f"echo after {width} clocks"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def modbus(dut):
    b = Bench(dut)
    baud = 1_000_000                                # the program's own rate would only simulate slower
    await b.start("inline_modbus", BAUD=baud)
    await b.put(0, NEW)
    await ClockCycles(dut.clk, 100)
    rec = Recorder(dut, rx=dut.pin[1].uo)
    meter, ctl = UartSource(dut.pin[3].ui, baud=baud, bits=8), UartSink(dut.pin[1].uo, baud=baud, bits=8)

    async def send(frame):
        await meter.write(bytes(frame))
        await meter.wait()
        await Timer(50, unit="us")
        return list(ctl.read_nowait())
    good = [1, 4, 2] + NEW
    for old in READINGS:
        frame = [1, 4, 2] + old
        assert await send(frame + crc16(frame)) == good + crc16(good)
        bad = crc16(frame)
        assert await send(frame + [bad[0] ^ 1, bad[1]]) != good + crc16(good), "an upstream error must stay visible"
    for frame in ([2, 4, 2, 9, 9], [1, 3, 2, 9, 9], [1, 4, 4, 1, 2, 3, 4], [1]):
        frame += crc16(frame)
        assert await send(frame) == frame, "other frames must pass unchanged"
    await b.put(0, [0xab, 0xcd])                    # takes effect from the frame after next
    frame = [1, 4, 2, 0, 0]
    await send(frame + crc16(frame))
    good = [1, 4, 2, 0xab, 0xcd]
    assert await send(frame + crc16(frame)) == good + crc16(good)
    assert rec.decode("uart:rx=rx:baudrate=1000000,modbus", "sc-crc") == ["CRC correct"] * 10


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def modbus_attach(dut):
    """Started while a character is on the line: that frame may arrive damaged, the next one must not."""
    b = Bench(dut)
    dut.pin[3].ui.value = 0
    await b.start("inline_modbus", BAUD=1_000_000)
    await b.put(0, NEW)
    meter, ctl = (kind(pin, baud=1_000_000, bits=8) for kind, pin in
                  ((UartSource, dut.pin[3].ui), (UartSink, dut.pin[1].uo)))
    good = [1, 4, 2] + NEW
    for n in range(2):
        frame = [1, 4, 2] + READINGS[n]
        await meter.write(bytes(frame + crc16(frame)))
        await meter.wait()
        await Timer(50, unit="us")
        got = list(ctl.read_nowait())
    assert got == good + crc16(good)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def modbus_break(dut):
    """After a break the line idles high again and the next frame passes unchanged."""
    b = Bench(dut)
    await b.start("inline_modbus", BAUD=1_000_000)
    await b.put(0, NEW)
    line = dut.pin[3].ui
    line.value = 0
    await Timer(25, unit="us")
    line.value = 1
    await Timer(50, unit="us")
    assert dut.pin[1].uo.value == 1
    meter, ctl = (kind(pin, baud=1_000_000, bits=8) for kind, pin in
                  ((UartSource, line), (UartSink, dut.pin[1].uo)))
    frame = [2, 4, 2, 9, 9]
    await meter.write(bytes(frame + crc16(frame)))
    await meter.wait()
    await Timer(50, unit="us")
    assert list(ctl.read_nowait()) == frame + crc16(frame)
