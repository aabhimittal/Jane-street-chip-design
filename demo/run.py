"""What the demo page runs, on the unchanged assembler and chip model of this repository. python3 demo/run.py checks it."""
import sys

sys.path.append("tools")
import limit  # noqa: E402
from asm import SETS, Program, header  # noqa: E402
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


SENDS = ("send 1", "send 0", "send 0", "send 1", "send the next bit of sr", "send 1, or 0 where sr has a 1",
         "send the checksum", "send 1, or 0 where the checksum has a 1")
EDITS = ("let it through unchanged", "flip it", "make it 0", "make it 1", "replace it with the next bit of sr",
         "flip it where sr has a 1", "replace it with the checksum",
         "flip it where the checksum register has a 1: the repair")
WHEN = ("", "if the match was true", "if the match was false", "if the line differed from what was sent",
        "if the line was as sent", "if it gave up or was cut short", "if a is high", "if a is low", "if b is high",
        "if b is low", "if e is high", "if e is low", "and count x down, unless x is 0", "and count y down, unless y is 0",
        "if the host has sent nothing", "if the host has not read its bytes")


def explain(w, inline):
    """One instruction word in plain English."""
    where = {0: "sr", 1: "x", 2: "y", 3: "the host", 4: "the checksum"}
    op, low = w >> 12, w & 255
    if w >> 15:
        n = (w >> 10 & 31) or 32
        act = "listen" if not inline and w & 0x3c0 == 0x1c0 else \
            (EDITS if inline else SENDS)[w >> 7 & 7]
        s = f"For {n} bit{'s' * (n > 1)}: {act}"
        for on, extra in ((w >> 6 & 1, "keep what arrives in sr"), (w >> 4 & 3 == 1, "add what arrives to the checksum"),
                          (w >> 4 & 3 == 2, "add what is sent to the checksum"),
                          (w >> 4 & 3 == 3, "note the change in the checksum register"),
                          (w >> 3 & 1, "check that the line agrees"), (w >> 2 & 1, "handle stuff bits"),
                          (w >> 1 & 1, "go silent if it does not agree")):
            s += f"; {extra}" * bool(on)
        return s
    if op == 1:
        n = w & 63
        if w >> 7 & 3 == 3:
            return f"Wait {n} cell{'s' * (n > 1)}" if n else "Wait for the end of this cell"
        what = ("is low", "is high", "falls", "rises", "changes")[w >> 9 & 7]
        return f"Wait until {'abe'[w >> 7 & 3]} {what}" + ", and time the bits from there" * (w >> 6 & 1) \
            + f", but at most {n} cells" * bool(n)
    if op == 2:
        parts = [f"set {k} to {w >> i + 1 & 1}" for k, i in SETS.items() if w >> i + 7 & 1]
        parts += ["forget old errors"] * (w >> 6 & 1) + ["end the edit"] * (w & 1)
        return (" and ".join(parts) or "do nothing").capitalize()
    if op == 3:
        return f"Go to word {low} {WHEN[w >> 8 & 15]}".strip()
    if op == 4:
        dst = w >> 9 & 7
        if dst == 4:
            return f"Start the checksum from all {'ones' if w & 1 else 'zeros'}"
        return f"Add {low} to {where[dst]}" if w >> 8 & 1 else f"{'Send' if dst == 3 else 'Put'} {low} {'to' if dst == 3 else 'in'} {where[dst]}"
    if op == 5:
        dst, src = where[w >> 9 & 7], where[min(w >> 6 & 7, 4)]
        nb = ", without waiting" * (w >> 3 & 1)
        return (f"Copy {src} to {dst}", f"Add {src} to {dst}", f"Xor {src} into {dst}", f"And {src} into {dst}")[w >> 4 & 3] \
            .replace("Copy the host to", "Take a byte from the host into").replace("Copy", "Send" if dst == "the host" else "Copy") + nb
    if op == 6:
        return f"Is {('sr', 'x', 'y', 'y')[w >> 10 & 3]} {'at least ' if w >> 9 & 1 else ''}{low}?" \
            + " Only if the match before was true too" * (w >> 8 & 1)
    if op == 7:
        return {0: f"Call word {low}", 1: "Go back to the caller", 2: "Stop", 3: "Go to the word in sr"}.get(w >> 8 & 15, "Do nothing")
    return "Do nothing"


def listing(program, text):
    """Per lane: [address, word, source, English]."""
    source = [line.split(";")[0].strip() for line in text.splitlines()]
    edits = lambda lane: bool(Program.flag(lane, "wire") or Program.flag(lane, "retimed"))
    return {n: [[i, f"{w:04x}", " ".join(source[no - 1].split()), explain(w, edits(lane))]
                for i, (w, no) in enumerate(zip(lane.words, lane.lines))] for n, lane in program.lanes.items()}


def build(program):
    """The chip, without the work of stepping lanes that have no program: their state never changes."""
    chip = Chip(program, 8 if max(program.lanes) > 3 else 4)
    for i, lane in enumerate(chip.lanes):
        if i not in program.lanes:
            lane.step = lambda *_: None
    return chip


def watch(chip, trace, now):
    """Append [clock, word, sr, x, y, checksum] of every watched lane when any of them changed."""
    for n, seen in trace.items():
        lane = chip.lanes[n]
        if seen:
            _, pc, sr, x, y, crc = seen[-1]
            if pc == lane.pc and sr == lane.sr and crc == lane.crc and x == lane.rx and y == lane.ry:
                continue
        seen.append([now, lane.pc, lane.sr, lane.rx, lane.ry, lane.crc])


def loading(program):
    """The words the host sends over SPI to load and start the program, one frame a line."""
    return "\n".join(" ".join(f"{w:04x}" for w in [header(1, *at)] + words) for *at, words in program.frames())


def vcd(rows, clocks):
    """The waveforms as a file for GTKWave and other viewers, at 60 MHz."""
    changes = sorted([(t, i, (r["first"] + k + 1) & 1) for i, r in enumerate(rows) for k, t in enumerate(r["flips"])])
    out = ["$timescale 1ps $end", "$scope module splice $end"]
    out += [f"$var wire 1 {chr(33 + i)} {r['name'].replace(' ', '_')} $end" for i, r in enumerate(rows)]
    out += ["$upscope $end", "$enddefinitions $end", "#0"] + [f"{r['first']}{chr(33 + i)}" for i, r in enumerate(rows)]
    last = 0
    for t, i, v in changes:
        if t != last:
            out.append(f"#{t * 1000000 // 60}")
            last = t
        out.append(f"{v}{chr(33 + i)}")
    return "\n".join(out + [f"#{clocks * 1000000 // 60}", ""])


def number(bits):
    return int("".join(map(str, bits)), 2)


def decode(kind, seen, bit):
    """Read the pins back without looking at the program. bit: clocks in a UART bit."""
    if kind == "ws2812":
        level, highs, start = seen["uo1"], [], 0
        for t in range(1, len(level)):
            if level[t] > level[t - 1]:
                start = t
            elif level[t] < level[t - 1]:
                highs.append(int(t - start > 36))           # 0.4 us is a 0, 0.8 us a 1
        return [number(highs[i:i + 8]) for i in range(0, len(highs) - 7, 8)]
    if kind == "uart":
        level, out, t = seen["uo1"], [], 1
        while t + bit * 10 < len(level) + bit // 2:
            if level[t] < level[t - 1]:
                at = [level[int(t + bit * (k + 0.5))] for k in range(10)]
                if at[9]:
                    out.append(number(at[8:0:-1]))
                t += int(bit * 9.5)
            t += 1
        return out
    if kind == "dmx512":
        level, out, ends, start = seen["uo1"], [], [], 0
        for t in range(1, len(level)):
            if level[t] < level[t - 1]:
                start = t
            elif level[t] > level[t - 1] and t - start >= 88 * 60:      # the shortest break a receiver has to accept
                ends.append((start, t))
        for (_, end), (stop, _) in zip(ends, ends[1:] + [(len(level), 0)]):
            out += ["break"] + decode("uart", {"uo1": level[end:stop]}, bit)
        return out
    if kind == "spi":
        d, c, cs = seen["uo1"], seen["uo2"], seen["uo3"]
        bits = [d[t] for t in range(1, len(c)) if c[t] > c[t - 1] and not cs[t]]
        return [number(bits[i:i + 8]) for i in range(0, len(bits) - 7, 8)]
    if kind == "i2c":
        sda, scl, out, bits = seen["uio0"], seen["uio1"], [], []
        for t in range(1, len(sda)):
            if scl[t] and scl[t - 1] and sda[t] != sda[t - 1]:
                out.append("stop" if sda[t] else "start")
                bits = []
            elif scl[t] > scl[t - 1]:
                bits.append(sda[t])
                if len(bits) == 9:
                    out += [number(bits[:8]), "refused" if bits[8] else "acknowledged"]
                    bits = []
        return out
    return []


def inline(text, command, reading, damage):
    """One SPI frame through the chip: the sensor answers 0x5a, the reading and its CRC on ui3; the controller reads uo1."""
    program = Program(text)
    chip, run = build(program), program.run_mask()
    sent = [0x5a, reading >> 8, reading & 255]
    sent.append(crc8(sent[1:]) ^ (0x10 if damage else 0))
    asked = [command, 0, 0, 0]
    sck, before, after, got, trace = [], [], [], [], {n: [] for n in program.lanes}

    def clocks(n, cs, clk, mosi, miso):
        for _ in range(n):
            chip.step(miso << 3 | clk << 4 | mosi << 5 | cs << 6 | 0x80, 0xff, run)
            if not cs:
                watch(chip, trace, len(sck))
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
    return dict(rows=[row("Clock", sck), row("Sensor sends", before), row("Computer gets", after)], clocks=len(sck),
                sent=sent, received=received, changed=changed, bit=2 * HALF,
                sent_ok=crc8(sent[1:3]) == sent[3], received_ok=crc8(received[1:3]) == received[3],
                code=listing(program, text), trace=trace)


def guard(text, command):
    """The byte that reaches the flash behind programs/flash_guard.s when the controller sends this command."""
    program, got = Program(text), 0
    chip, run = build(program), program.run_mask()

    def clocks(n, cs, sck, mosi):
        for _ in range(n):
            chip.step(sck << 4 | mosi << 5 | cs << 6 | 0x88, 0xff, run)
    clocks(60, 1, 0, 0)
    for i in range(8):
        clocks(HALF, 0, 0, command >> 7 - i & 1)
        got = got << 1 | chip.outputs()[0] >> 1 & 1
        clocks(HALF, 0, 1, command >> 7 - i & 1)
    return got


def still(lane):
    """(all that a clock can change in a lane except its countdowns, clocks until a countdown acts)"""
    left = lane.left if lane.cell in ("first", "second") else 1 << 20
    if lane.late:
        left = min(left, lane.late[0] - 1)
    if lane.mute:
        left = 0                                            # a third countdown, too rare to bother
    return [v for k, v in vars(lane).items() if k not in ("left", "late", "mcount", "prog", "to_lane", "to_host")] + \
        [len(lane.to_lane), len(lane.to_host)], left


def free(text, data, clocks, kind=""):
    """Any program on its own: a wire from uo1 to ui3, other inputs high, uio pins pulled up, the bytes go to the FIFO of
    the first lane. Ends when that lane waits for more bytes, or after this many clocks."""
    program = Program(text)
    first = min(program.lanes)
    chip, run, data = build(program), program.run_mask(), list(data)
    names = {pin: f"uo{pin + 1}" if pin < 7 else f"uio{pin - 7}" for pin in sorted(program.pins)}
    seen, line, uo, left = {pin: [] for pin in names}, 0xff, 2, 0
    trace, answers, host = {n: [] for n in program.lanes}, [], chip.lanes[first]
    loop, t, lanes, before = 0 in names, -1, [chip.lanes[n] for n in program.lanes], None
    for _ in range(4):                                      # the host starts the lanes when the pins have settled
        chip.step(0xf0 | (uo << 2 & 8 if loop else 8), line, 0)
        uo, out, oe = chip.outputs()
        line = out & oe | ~oe & 0xff
    while t + 1 < clocks:
        t += 1
        pins = uo, line
        push = {first: data.pop(0)} if data and len(host.to_lane) < 3 else {}
        answers += [lane.to_host[0] for lane in chip.lanes if lane.to_host]
        chip.step(0xf0 | (uo << 2 & 8 if loop else 8), line, run, push, range(8))
        watch(chip, trace, t)
        uo, out, oe = chip.outputs()
        line = out & oe | ~oe & 0xff
        for pin in names:
            seen[pin].append((uo >> pin + 1 if pin < 7 else line >> pin - 7) & 1)
        idle = host.busy and host.prog[host.pc] & 0xf1c8 == 0x50c0 and not (host.to_lane or data)
        left = left + 1 if idle else 0
        if left > 900:                                      # time for the last bit, and for a receiver to finish
            break
        # Two equal clocks with steady pins: the next ones are equal too, up to the end of a countdown. Skip them.
        ahead = min(still(lane)[1] for lane in lanes)
        if ahead < 4 or pins != (uo, line) or chip.s1 != chip.s2 or (data and len(host.to_lane) < 3):
            before = None
            continue
        now = [still(lane)[0] for lane in lanes]
        if now != before:
            before = now
            continue
        ahead = min(ahead, clocks - 1 - t, 901 - left if idle else ahead)
        t, left, before = t + ahead, left + ahead if idle else left, None
        for lane in lanes:
            lane.left -= ahead if lane.cell in ("first", "second") else 0
            lane.mcount = lane.mcount + ahead & 0xfff if lane.opendrain else 0
            if lane.late:
                lane.late[0] -= ahead
        for bits in seen.values():
            bits += bits[-1:] * ahead
        if left > 900:
            break
    t1, t2 = program.lanes[first].cfg & 0xfff, program.lanes[first].cfg >> 16 & 0xfff
    try:
        decoded = decode(kind, {names[p]: v for p, v in seen.items()}, t1 + t2 + 2)
    except KeyError:                                        # an edited program may no longer use the pins
        decoded = []
    return dict(rows=[row(names[p], v) for p, v in seen.items()], clocks=t + 1, done=left > 900, decoded=decoded,
                answers=answers, code=listing(program, text), trace=trace, load=loading(program))


if __name__ == "__main__":
    import pathlib
    programs = pathlib.Path(__file__).parent.parent / "programs"
    text = (programs / "inline_spi_sensor.s").read_text()
    for reading in (0, 0xffff, 0x1234, 0x654a):
        r = inline(text, 0xe3, reading, False)
        assert r["received"] == [0x5a, 0x12, 0x34, crc8([0x12, 0x34])] and r["received_ok"], r
        assert inline(text, 0xe5, reading, False)["received"] == r["sent"], "another command must pass unchanged"
        assert not inline(text, 0xe3, reading, True)["received_ok"], "damage must stay visible"
    forgot = text.replace("bit  8 xcrc", "bit  8 pass")
    r = inline(forgot, 0xe3, 0x654a, False)
    assert forgot != text and r["received"][1:3] == [0x12, 0x34] and not r["received_ok"], "no repair, no valid checksum"
    assert [t[0] for t in r["trace"][0]] == sorted({t[0] for t in r["trace"][0]}) and len(r["code"][0]) == 10
    for reading in (0, 0x3b13, 0x3b14, 0x9000, 0xbe40, 0xbe41, 0xffff):
        r = inline(limit.limit(0x3b14, 0xbe40), 0xe3, reading, False)
        assert r["received"][1] << 8 | r["received"][2] == min(max(reading, 0x3b14), 0xbe40) and r["received_ok"], r
    read = lambda name: (programs / f"{name}.s").read_text()
    for kind, name, data, decoded, answers in (
            ("ws2812", "ws2812", [0xa5, 0, 0xff], [0xa5, 0, 0xff], []),
            ("uart", "uart", b"Hi!", list(b"Hi!"), list(b"Hi!")),
            ("spi", "spi_controller_mode0", [2, 0xa5, 0x3c, 0x0f], [0xa5, 0x3c, 0x0f], [0xa5, 0x3c, 0x0f]),
            ("i2c", "i2c_controller", [0x90, 0, 0x55], ["start", 0x90, "refused", "stop"], [0]),
            ("dmx512", "by_ai/dmx512", [0, 255, 59, 31, 0, 1], ["break", 0, 255, 59, 31, "break", 0, 1], [])):
        r = free(read(name), data, 40000, kind)
        assert r["done"] and r["decoded"] == decoded and r["answers"] == answers, (name, r["decoded"], r["answers"])
    file = vcd([dict(name="Sensor sends", first=1, flips=[60, 120])], 180)
    assert file.endswith("#0\n1!\n#1000000\n0!\n#2000000\n1!\n#3000000\n"), file
    assert loading(Program(text)).splitlines()[-1] == "c000 0003", loading(Program(text))
    for path in programs.rglob("*.s"):
        for lane in listing(Program(path.read_text()), path.read_text()).values():
            assert all(len(line[3]) > 3 for line in lane), path
    assert explain(0x8000 | 8 << 10 | 7 << 7, True).startswith("For 8 bits: flip it where the checksum")
    assert explain(0xa1c0, False) == "For 8 bits: listen; keep what arrives in sr"
    assert explain(0x8000, False) == "For 32 bits: send 1"
    assert [guard(read("flash_guard"), op) for op in (0x06, 0x07, 0x04, 0x03, 0xc7)] == [0x04, 0x05, 0x04, 0x03, 0xc7]
    print("ok")
