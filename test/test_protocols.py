# SPDX-License-Identifier: Apache-2.0
"""Protocol programs against third-party device models and sigrok's decoders."""
import os
import random
import sys
from types import SimpleNamespace

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from cocotbext.i2c import I2cMaster, I2cMemory
from cocotbext.spi import SpiBus, SpiConfig, SpiMaster, SpiSlaveBase
from cocotbext.uart import UartSink, UartSource

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import PROGRAMS, Bench, asm  # noqa: E402
from recorder import Recorder  # noqa: E402


def data(n, seed=1):
    r = random.Random(seed)
    return [0x00, 0xff, 0x55][:n] + [r.randrange(256) for _ in range(n - 3)]


def hexes(values):
    return [f"{v:02X}" for v in values]


def bus(dut, sclk, mosi, miso, cs):
    """SpiBus wants signals by name on one object."""
    nets = SimpleNamespace(sclk=sclk, mosi=mosi, miso=miso, cs=cs, _name="spi", _path="spi", _log=dut._log)
    return SpiBus(nets, cs_name="cs")


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(baud=[115200, 1_000_000, 3_000_000])
async def uart(dut, baud):
    b = Bench(dut)
    await b.start("uart", BAUD=baud)
    rec = Recorder(dut, tx=dut.pin[1].uo, rx=dut.pin[3].ui)
    await ClockCycles(dut.clk, 20)
    sink, source = UartSink(dut.pin[1].uo, baud=baud, bits=8), UartSource(dut.pin[3].ui, baud=baud, bits=8)
    out, back = data(6), data(4, 2)
    await source.write(bytes(back))
    await b.put(0, out)
    assert await b.get(1, 4) == back
    got = []
    while len(got) < len(out):
        got += list(await sink.read())
    assert got == out
    await Timer(2_000_000_000 // baud, unit="ns")
    assert rec.decode("uart", "tx-data", tx="tx", baudrate=baud) == hexes(out)
    assert rec.decode("uart", "rx-data", rx="rx", baudrate=baud) == hexes(back)


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(ppm=[-20000, 20000])
async def uart_clock_error(dut, ppm):
    """The receiver tolerates a transmitter whose clock is 2% off, and a glitch on the idle line."""
    b = Bench(dut)
    await b.start("uart")
    dut.pin[3].ui.value = 0
    await Timer(1, unit="us")
    dut.pin[3].ui.value = 1
    await Timer(20, unit="us")
    await UartSource(dut.pin[3].ui, baud=115200 + 115200 * ppm // 10**6, bits=8).write(bytes(data(4)))
    assert await b.get(1, 4) == data(4)


class SpiDevice(SpiSlaveBase):
    def __init__(self, spibus, mode, replies):
        self._config = SpiConfig(cpol=mode >> 1, cpha=mode & 1)
        self.replies, self.got = replies, []
        super().__init__(spibus)

    async def _transaction(self, frame_start, frame_end):
        await frame_start
        for i in range(len(self.replies)):
            tx = self.replies[i]
            if not self._config.cpha:           # first bit goes out with CS, the rest after each sample
                self._miso.value = tx >> 7
                tx = tx << 1 & 0xff
            self.got.append(await self._shift(8, tx))


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(mode=range(4))
async def spi_controller(dut, mode):
    b = Bench(dut)
    await b.start(f"spi_controller_mode{mode}")
    nets = dict(sclk=dut.pin[2].uo, mosi=dut.pin[1].uo, miso=dut.pin[3].ui, cs=dut.pin[3].uo)
    rec = Recorder(dut, clk=nets["sclk"], mosi=nets["mosi"], miso=nets["miso"], cs=nets["cs"])
    out, back = data(5), data(5, 3)
    await ClockCycles(dut.clk, 20)
    dev = SpiDevice(bus(dut, **nets), mode, back)
    sender = cocotb.start_soon(b.put(0, [4] + out[:3]))
    await sender
    got = await b.get(0, 2)
    await b.put(0, out[3:])
    got += await b.get(0, 3)
    assert got == back
    assert dev.got == out
    await ClockCycles(dut.clk, 100)
    pins = dict(clk="clk", mosi="mosi", miso="miso", cs="cs", cpol=mode >> 1, cpha=mode & 1)
    assert rec.decode("spi", "mosi-data", **pins) == hexes(out)
    assert rec.decode("spi", "miso-data", **pins) == hexes(back)


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(mode=range(4))
async def spi_device(dut, mode):
    b = Bench(dut)
    dut.pin[4].ui.value = mode >> 1
    await b.start(f"spi_device_mode{mode}")
    nets = dict(sclk=dut.pin[4].ui, mosi=dut.pin[3].ui, miso=dut.pin[0].io, cs=dut.pin[5].ui)
    rec = Recorder(dut, clk=nets["sclk"], mosi=nets["mosi"], miso=nets["miso"], cs=nets["cs"])
    master = SpiMaster(bus(dut, **nets), SpiConfig(sclk_freq=2e6, cpol=bool(mode >> 1), cpha=bool(mode & 1),
                                                   frame_spacing_ns=2000))
    out, back = data(4), data(4, 5)
    await b.put(0, back)                        # replies travel with the bytes they answer
    await ClockCycles(dut.clk, 50)
    await master.write(out[:3], burst=True)
    await master.write(out[3:], burst=True)     # second frame: the device realigns on CS
    assert list(await master.read(4)) == back
    assert await b.get(0, 4) == out
    await ClockCycles(dut.clk, 100)
    pins = dict(clk="clk", mosi="mosi", miso="miso", cs="cs", cpol=mode >> 1, cpha=mode & 1)
    assert rec.decode("spi", "mosi-data", **pins) == hexes(out)
    assert dut.pin[0].io.value == 1, "MISO must be released while CS is high"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def i2c_controller(dut):
    b = Bench(dut)
    await b.start("i2c_controller")
    sda, scl = dut.pin[0], dut.pin[1]
    rec = Recorder(dut, sda=sda.io, scl=scl.io)
    mem = I2cMemory(sda=sda.io, sda_o=sda.dev, scl=scl.io, scl_o=scl.dev, addr=0x50, size=256)
    mem.write_mem(0x20, bytes(data(3, 7)))
    await b.put(0, [0xa0, 2, 0x10, 0xab, 0xcd])         # write two bytes at 0x10
    assert await b.get(0, 1) == [1]
    await b.put(0, [0xa0, 0, 0x20])                     # set the address to 0x20
    assert await b.get(0, 1) == [1]
    await b.put(0, [0xa1, 2])                           # read three bytes
    assert await b.get(0, 4) == [1] + data(3, 7)
    assert mem.read_mem(0x10, 2) == b"\xab\xcd"
    await b.put(0, [0x42, 1, 0xa0, 0x00])               # nobody at 0x21: the two bytes go nowhere
    assert await b.get(0, 1) == [0]
    await b.put(0, [0xa0, 0, 0x20])
    assert await b.get(0, 1) == [1]
    await ClockCycles(dut.clk, 2500)
    got = rec.decode("i2c", "data-write:data-read", scl="scl", sda="sda")
    assert got == [f"Data write: {v}" for v in ("10", "AB", "CD", "20")] + \
        [f"Data read: {v}" for v in hexes(data(3, 7))] + ["Data write: 20"]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def i2c_stretch(dut):
    """A device that holds SCL low for 20 us before each byte it sends does not corrupt it."""
    class Slow(I2cMemory):
        async def handle_read(self):
            self._set_scl(1)            # the base class pulls SCL low as it rises; real devices wait until it is low
            if int(self.scl.value):
                await FallingEdge(self.scl)
            self._set_scl(0)
            await Timer(20, unit="us")
            return await super().handle_read()
    b = Bench(dut)
    await b.start("i2c_controller")
    sda, scl = dut.pin[0], dut.pin[1]
    rec = Recorder(dut, sda=sda.io, scl=scl.io)
    Slow(sda=sda.io, sda_o=sda.dev, scl=scl.io, scl_o=scl.dev, addr=0x50, size=256).write_mem(0, b"\x9a\x31")
    await b.put(0, [0xa1, 1])
    assert await b.get(0, 3) == [1, 0x9a, 0x31]
    held = max(len(run) for run in "".join("01"[v >> 1 & 1] for v in rec.data).split("1"))
    assert held > 19 * 60, "SCL was never stretched"


@cocotb.test(timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(speed=[100e3, 400e3])
async def i2c_device(dut, speed):
    b = Bench(dut)
    await b.start("i2c_device")
    sda, scl = dut.pin[0], dut.pin[1]
    rec = Recorder(dut, sda=sda.io, scl=scl.io)
    master = I2cMaster(sda=sda.io, sda_o=sda.dev, scl=scl.io, scl_o=scl.dev, speed=2 * speed)  # its clock runs at half the speed given
    await b.put(0, data(4, 9))
    await master.write(0x50, bytes(data(3)))
    await master.write(0x51, b"\x77")                   # another address: must stay silent
    assert list(await master.read(0x50, 3)) == data(4, 9)[:3]
    await master.send_stop()
    assert await b.get(0, 3) == data(3)
    await Timer(20, unit="us")
    got = rec.decode("i2c", "data-read", scl="scl", sda="sda")
    assert got == [f"Data read: {v}" for v in hexes(data(4, 9)[:3])]
    assert "NACK" in rec.decode("i2c", "nack", scl="scl", sda="sda")


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def instructions(dut):
    """What no example program and no random program uses: halt, jump to an address in sr, both counters, full FIFOs."""
    b = Bench(dut)
    dut.board.value = 1
    await b.reset()
    await b.load(asm.Program("""
.lane 0
.pin uo1=x
        load y 3
        load x 1
loop:   mov  fifo y             ; 3 2 1 0, then 1 0
        jmp  y-- loop
        load y 1
        jmp  x-- loop
        load sr 11              ; address of "there"
        jmpsr
        load fifo 0xee
        halt
        nop
there:  mov  fifo sr
        set  x=0
        halt
        load fifo 0xdd
        set  x=1
"""))
    await ClockCycles(dut.clk, 200)
    assert dut.pin[1].uo.value == 1, "waits while the FIFO to the host is full"
    assert await b.get(0, 7) == [3, 2, 1, 0, 1, 0, 11]
    await ClockCycles(dut.clk, 200)
    assert dut.pin[1].uo.value == 0, "halt must hold"
    word = (await b.read(asm.FIFO, 0, 0x80))[0]
    assert word >> 8 & 7 == 0, "nothing is sent after halt"
    assert await b.read(asm.CTL, 0, 0) == [0x800d], "the status shows halted, no flags and the address of the halt"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def program_memory(dut):
    """The host reads a program back without changing it, and cannot overwrite one that runs."""
    b = Bench(dut)
    await b.reset()
    words = [0x0000, 0xffff, 0xa5c3, 0x1234]
    # The address wraps from 0xff to 0. One word more than is read, because the port fetches one ahead.
    await b.write(asm.PROG, 7, 0xfd, words + [0])
    for _ in range(2):
        assert await b.read(asm.PROG, 7, 0xfd, 4) == words
    program = asm.Program(".lane 7\nloop: jmp loop\nnop")
    await b.load(program)
    await b.write(asm.PROG, 7, 0, [0x5555] * 4)
    await b.write(asm.CTL, 0, 0, [0])
    assert await b.read(asm.PROG, 7, 0) == program.lanes[7].words[:1]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def host_clock(dut):
    """The host reads correctly at clk/8 whatever the phase of its clock, and with up to 5% error in the duty cycle."""
    b = Bench(dut)
    await b.reset()
    words = [0xa5c3, 0x8001, 0x7ffe, 0xffff, 0x0000, 0x9669]
    await b.write(asm.PROG, 2, 0, words + [0])          # the port fetches one word ahead
    clock = 16.666

    async def half(clocks):
        await Timer(round(clocks * clock, 3), unit="ns", round_mode="round")
    for high in (3.6, 4, 4.4):
        for phase in range(8):
            await FallingEdge(dut.clk)
            await half(phase / 8 + 0.03)
            got = []
            b.host = 0b000
            b.pins()
            for w in [asm.header(0, asm.PROG, 2, 0)] + [0] * len(words):
                v = 0
                for i in range(15, -1, -1):
                    b.host = (w >> i & 1) << 2
                    b.pins()
                    await half(8 - high)
                    v = v << 1 | int(dut.uo_out.value) & 1
                    b.host |= 1
                    b.pins()
                    await half(high)
                got.append(v)
            b.host = 0b010
            b.pins()
            await half(8)
            assert got[1:] == words, f"high {high} clocks, phase {phase}/8"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def long_read(dut):
    """One host frame reads more bytes from a FIFO than the address has values."""
    b = Bench(dut)
    await b.reset()
    await b.load(asm.Program(".lane 0\nloop: mov fifo x\nadd x 1\njmp loop"))
    assert [w & 0xff for w in await b.read(asm.FIFO, 0, 0, 300)] == [i & 0xff for i in range(300)]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def change_program(dut):
    """Loading another program lets go of a shared bus at once and never pulls it low."""
    b = Bench(dut)
    await b.start("i2c_controller")
    await ClockCycles(dut.clk, 100)
    rec = Recorder(dut, sda=dut.pin[0].io, scl=dut.pin[1].io)
    await b.load(asm.Program((PROGRAMS / "inline_spi_sensor.s").read_text()))
    assert set(rec.data) == {3}
    for twice in (".in a=ui4 b=ui5\n.in a=ui6", ".rate 1000\n.half 5 5", ".poly 8 7\n.poly 8 7"):
        try:
            asm.Program(".lane 0\n" + twice)
        except asm.AsmError:
            continue
        assert False, f"accepted {twice!r}"
