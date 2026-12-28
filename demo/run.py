"""What the demo page runs, on the unchanged assembler and chip model of this repository. python3 demo/run.py checks it."""
import sys

sys.path.append("tools")
from asm import Program  # noqa: E402
from model import Chip  # noqa: E402

HALF = 30                       # clocks in half an SPI bit: 1 MHz at a 60 MHz chip clock


def crc8(data):
    r = 0xff
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = (r << 1 ^ (0x31 if r & 0x80 else 0)) & 0xff
    return r


def row(name, levels):
    """A line as its first level and the clocks at which it changes."""
    return dict(name=name, first=levels[0], flips=[i for i in range(1, len(levels)) if levels[i] != levels[i - 1]])


def inline(text, command, reading, damage):
    """One SPI frame through the chip: the sensor answers 0x5a, the reading and its CRC on ui3; the controller reads uo1."""
    program = Program(text)
    chip, run = Chip(program, 4), program.run_mask()
    sent = [0x5a, reading >> 8, reading & 255]
    sent.append(crc8(sent[1:]) ^ (0x10 if damage else 0))
    asked = [command, 0, 0, 0]
    sck, before, after, got = [], [], [], []

    def clocks(n, cs, clk, mosi, miso):
        for _ in range(n):
            chip.step(miso << 3 | clk << 4 | mosi << 5 | cs << 6 | 0x80, 0xff, run)
            if not cs:
                sck.append(clk), before.append(miso), after.append(chip.outputs()[0] >> 1 & 1)
    clocks(100, 1, 0, 0, 1)
    for i in range(32):
        mosi, miso = (w[i // 8] >> 7 - i % 8 & 1 for w in (asked, sent))
        clocks(HALF, 0, 0, mosi, miso)
        got.append(after[-1])
        clocks(HALF, 0, 1, mosi, miso)
    clocks(HALF, 0, 0, 0, 1)
    received = [int("".join(map(str, got[i:i + 8])), 2) for i in (0, 8, 16, 24)]
    changed = [i for i in range(32) if got[i] != sent[i // 8] >> 7 - i % 8 & 1]
    return dict(rows=[row("Clock", sck), row("Sensor sends", before), row("Controller gets", after)], clocks=len(sck),
                sent=sent, received=received, changed=changed, bit=2 * HALF,
                sent_ok=crc8(sent[1:3]) == sent[3], received_ok=crc8(received[1:3]) == received[3])


def free(text, data, clocks):
    """Any program on its own: inputs idle high, uio pins pulled up, the bytes go to the FIFO of the first lane."""
    program = Program(text)
    chip, run, data = Chip(program), program.run_mask(), list(data)
    first = min(program.lanes)
    names = {pin: f"uo{pin + 1}" if pin < 7 else f"uio{pin - 7}" for pin in sorted(program.pins)}
    seen, line = {pin: [] for pin in names}, 0xff
    for _ in range(clocks):
        push = {first: data.pop(0)} if data and len(chip.lanes[first].to_lane) < 3 else {}
        chip.step(0xf8, line, run, push, range(8))
        uo, out, oe = chip.outputs()
        line = out & oe | ~oe & 0xff
        for pin in names:
            seen[pin].append((uo >> pin + 1 if pin < 7 else line >> pin - 7) & 1)
    return dict(rows=[row(names[p], v) for p, v in seen.items()], clocks=clocks,
                words={n: [f"{w:04x}" for w in lane.words] for n, lane in program.lanes.items()})


if __name__ == "__main__":
    import pathlib
    programs = pathlib.Path(__file__).parent.parent / "programs"
    text = (programs / "inline_spi_sensor.s").read_text()
    for reading in (0, 0xffff, 0x1234, 0x654a):
        r = inline(text, 0xe3, reading, False)
        assert r["received"] == [0x5a, 0x12, 0x34, crc8([0x12, 0x34])] and r["received_ok"], r
        assert inline(text, 0xe5, reading, False)["received"] == r["sent"], "another command must pass unchanged"
        assert not inline(text, 0xe3, reading, True)["received_ok"], "damage must stay visible"
    high = [b - a for a, b in zip(*[iter(free((programs / "ws2812.s").read_text(), [0xa5], 700)["rows"][0]["flips"])] * 2)]
    assert [h > 36 for h in high] == [int(b) for b in f"{0xa5:08b}"], high
    print("ok")
