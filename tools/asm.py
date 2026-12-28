#!/usr/bin/env python3
"""Splice assembler. `asm.py prog.s` prints the host SPI frames that load and start a program.

The language is described in docs/isa.md.
"""
import re
import sys

INPUTS = {**{f"ui{i + 3}": i for i in range(5)}, **{f"uio{i}": i + 5 for i in range(8)},
          "zero": 13, "flag1": 14, "flag2": 15}     # flag1: lane^1's flag, flag2: lane^2's
OUTPUTS = {**{f"uo{i}": i - 1 for i in range(1, 8)}, **{f"uio{i}": i + 7 for i in range(8)}}
# name: bit in the 96-bit lane configuration
FLAGS = dict(ext=36, lvl1=37, ret=38, gen=39, stretch=40, wire=41, retimed=42, lsb=43, nrzi=44,
             resync=45, fallsync=46, opendrain=47, crcinv=48, can=49, usb=50, manch=51, diff=52,
             c0=53, oe0=54, d0=55, gate=56, startstop=57, hold=58)
ACTS = {n: i for i, n in enumerate("pass flip zero one shift xshift crc xcrc".split())}
FEEDS = dict(none=0, out=2, delta=3) | {"in": 1}
CONDS = {n: i for i, n in enumerate(
    "always eq !eq ne !ne to a !a b !b e !e x-- y-- empty full".split())}
WAITS = dict(low=0, high=1, fall=2, rise=3, edge=4)
REGS = dict(sr=0, x=1, y=2, fifo=3, crc=4)
SETS = dict(d=0, c=1, x=2, oe=3, fl=4)
PROG, CFG, PINS, FIFO, CTL = range(5)


class AsmError(Exception):
    pass


def num(s, lo, hi, env):
    try:
        v = int(env.get(s, s), 0) if isinstance(env.get(s, s), str) else env[s]
    except ValueError:
        raise AsmError(f"not a number: {s}")
    if not lo <= v <= hi:
        raise AsmError(f"{s} is outside {lo}..{hi}")
    return v


def pick(table, name, what):
    if name not in table:
        raise AsmError(f"unknown {what} '{name}' (one of: {' '.join(table)})")
    return table[name]


class Lane:
    def __init__(self):
        self.cfg, self.words, self.labels, self.fix, self.lines, self.given = 0, [], {}, [], [], set()


class Program:
    """Result of assembling: per-lane configuration and code, pin routing."""

    def __init__(self, text):
        self.lanes, self.pins, self.clock, self.env = {}, {}, 60_000_000, {}
        cur = None
        for no, line in enumerate(text.splitlines(), 1):
            line = line.split(";")[0].strip()
            try:
                if m := re.match(r"(\w+):\s*(.*)", line):
                    if cur is None:
                        raise AsmError("label before .lane")
                    if m[1] in cur.labels:
                        raise AsmError(f"label '{m[1]}' defined twice")
                    cur.labels[m[1]], line = len(cur.words), m[2]
                if not line:
                    continue
                w = line.replace(",", " ").split()
                if w[0] == ".lane":
                    n = num(w[1], 0, 7, self.env)
                    if n in self.lanes:
                        raise AsmError(f"lane {n} defined twice")
                    cur = self.lanes[n] = Lane()
                    cur.n = n
                elif w[0] == ".clock":
                    self.clock = num(w[1], 1, 10**9, self.env)
                elif w[0] == ".equ":
                    self.env[w[1]] = num(w[2], 0, 2**32 - 1, self.env)
                elif cur is None:
                    raise AsmError("code before .lane")
                elif w[0][0] == ".":
                    self.directive(cur, w)
                else:
                    cur.words.append(self.instr(cur, w))
                    cur.lines.append(no)
                    if len(cur.words) > 256:
                        raise AsmError("program is longer than 256 words")
            except AsmError as err:
                raise AsmError(f"line {no}: {err}") from None
            except IndexError:
                raise AsmError(f"line {no}: missing operand") from None
        for n, lane in self.lanes.items():
            for at, label in lane.fix:
                if label not in lane.labels:
                    raise AsmError(f"line {lane.lines[at]}: unknown label '{label}'")
                if lane.labels[label] > 255:
                    raise AsmError(f"line {lane.lines[at]}: label '{label}' is past the last word")
                lane.words[at] |= lane.labels[label]
            self.check(n, lane)

    @staticmethod
    def flag(lane, name):
        return lane.cfg >> FLAGS[name] & 1

    def check(self, n, lane):
        """Refuse programs whose meaning the hardware cannot deliver."""
        f = lambda name: self.flag(lane, name)
        inline = f("wire") or f("retimed")
        for bad in (("wire", "retimed"), ("ext", "gen"), ("can", "usb"), ("diff", "gen"), ("wire", "nrzi")):
            if f(bad[0]) and f(bad[1]):
                raise AsmError(f"lane {n}: .cfg {bad[0]} and {bad[1]} exclude each other")
        for w, line in zip(lane.words, lane.lines):
            if not w >> 15:
                continue
            act, feed = w >> 7 & 7, w >> 4 & 3
            if inline and (f("can") or f("usb")) and act != ACTS["pass"]:
                raise AsmError(f"line {line}: an edit on a bit-stuffed line can change the number of "
                               "stuff bits, and an inline lane cannot lengthen a frame")
            if feed == FEEDS["delta"] and not inline:
                raise AsmError(f"line {line}: feed=delta needs an inline lane (.cfg wire or retimed)")

    def directive(self, lane, w):
        put = lambda lo, v: setattr(lane, "cfg", lane.cfg | v << lo)

        def once(what):
            if what in lane.given:
                raise AsmError(f"{what} given twice")
            lane.given.add(what)
        if w[0] == ".cfg":
            for f in w[1:]:
                put(pick(FLAGS, f, "flag"), 1)
        elif w[0] == ".in":                                    # .in a=ui3 b=uio1 e=flag1
            for kv in w[1:]:
                k, _, v = kv.partition("=")
                once(f"input {k}")
                put({"a": 12, "b": 28, "e": 32}.get(k) or pick({}, k, "input"), pick(INPUTS, v, "input"))
        elif w[0] in (".rate", ".half"):                       # .rate <bits/s> [sample point %]
            once("cell timing")
            if w[0] == ".rate":
                cell = self.clock / num(w[1], 1, 10**9, self.env)
                t1 = round(cell * num(w[2] if len(w) > 2 else "50", 1, 99, self.env) / 100)
                t2 = round(cell) - t1
            else:                                              # .half <clocks> <clocks>
                t1, t2 = (num(v, 1, 4096, self.env) for v in w[1:3])
            if not (2 <= t1 <= 4096 and 2 <= t2 <= 4096):
                raise AsmError(f"half cells of {t1} and {t2} clocks do not fit in 2..4096")
            put(0, t1 - 1)
            put(16, t2 - 1)
        elif w[0] == ".poly":                                  # .poly <width> <polynomial>
            once("polynomial")
            width = num(w[1], 1, 32, self.env)
            p = num(w[2], 1, 2**width - 1, self.env)
            if not p & 1:
                raise AsmError("a checksum polynomial ends in 1")
            p <<= 32 - width
            put(64, p >> 16)
            put(80, p & 0xffff)
        elif w[0] == ".pin":                                   # .pin uo1=d  .pin uio0=d:od
            for kv in w[1:]:
                pin, _, v = kv.partition("=")
                sig, _, mode = v.partition(":")
                o = pick(OUTPUTS, pin, "output pin")
                if o in self.pins:
                    raise AsmError(f"{pin} routed twice")
                if mode and o < 7:
                    raise AsmError(f"{pin} is always driven")
                self.pins[o] = (lane.n << 2 | pick(dict(d=0, c=1, x=2, low=3), sig, "signal"),
                                pick({"": 1, "oe": 2, "od": 3}, mode, "pin mode"))
        else:
            raise AsmError(f"unknown directive {w[0]}")

    def instr(self, lane, w):
        op, a, env = w[0], w[1:], self.env
        target = lambda label: lane.fix.append((len(lane.words), label)) or 0
        if op == "bit":                                        # bit 8 shift samp feed=out chk stuff rel
            v = 0x8000 | (num(a[0], 1, 32, env) & 31) << 10 | pick(ACTS, a[1], "action") << 7
            for f in a[2:]:
                if f.startswith("feed="):
                    v |= pick(FEEDS, f[5:], "feed") << 4
                else:
                    v |= 1 << pick(dict(samp=6, chk=3, stuff=2, rel=1), f, "option")
            return v
        if op == "wait":                                       # wait fall a align to=10
            v = 0x1000 | pick(WAITS, a[0], "condition") << 9 | pick(dict(a=0, b=1, e=2), a[1], "input") << 7
            for f in a[2:]:
                if f == "align":
                    v |= 0x40
                elif f.startswith("to="):
                    v |= num(f[3:], 1, 63, env)
                else:
                    raise AsmError(f"unknown option '{f}'")
            return v
        if op == "delay":                                      # delay <cells>, 0: to the end of this one
            return 0x1180 | num(a[0], 0, 63, env)
        if op == "set":                                        # set d=1 oe=0 clear pass
            v = 0x2000
            for f in a:
                k, _, val = f.partition("=")
                if f in ("clear", "pass"):
                    v |= 0x40 if f == "clear" else 1
                else:
                    i = pick(SETS, k, "signal")
                    v |= 0x80 << i | num(val, 0, 1, env) << (i + 1)
            return v
        if op == "jmp":                                        # jmp loop / jmp eq done / jmp x-- loop
            cond = a[0] if len(a) > 1 else "always"
            return 0x3000 | pick(CONDS, cond, "condition") << 8 | target(a[-1])
        if op in ("load", "add") and a[1] not in REGS and a[1] not in ("ones", "zeros"):
            return 0x4000 | pick(REGS, a[0], "register") << 9 | (op == "add") << 8 | num(a[1], 0, 255, env)
        if op == "load" and a[0] == "crc":                     # load crc ones / zeros
            return 0x4800 | pick(dict(zeros=0, ones=1), a[1], "checksum seed")
        if op in ("mov", "add", "xor", "and"):                 # mov sr fifo nb
            v = 0x5000 | pick(REGS, a[0], "register") << 9 | pick(REGS, a[1], "register") << 6
            v |= dict(mov=0, add=1, xor=2).get(op, 3) << 4
            if op != "mov" and a[0] not in ("sr", "x", "y"):
                raise AsmError(f"{op} works on sr, x and y")
            for f in a[2:]:
                v |= pick(dict(nb=8), f, "option")
            return v
        if op == "match":                                      # match sr 0x42 / match x >= 5 and
            v = 0x6000 | pick(dict(sr=0, x=1, y=2), a[0], "register") << 10
            rest = a[1:]
            if rest[0] == ">=":
                v, rest = v | 0x200, rest[1:]
            v |= num(rest[0], 0, 255, env)
            for f in rest[1:]:
                v |= pick({"and": 0x100}, f, "option")
            return v
        if op == "call":
            return 0x7000 | target(a[0])
        if op in ("ret", "halt", "jmpsr"):
            return 0x7100 + 0x100 * ("ret", "halt", "jmpsr").index(op)
        if op == "nop":
            return 0
        raise AsmError(f"unknown instruction '{op}'")

    def frames(self, start=True):
        """[(space, lane, address, [words])] in loading order."""
        out = [(CTL, 0, 0, [0]), (PINS, 0, 5, [0])]             # first let go of the uio pins of the program before
        for n, lane in self.lanes.items():
            out.append((CFG, n, 0, [lane.cfg >> 16 * i & 0xffff for i in range(6)]))
            if lane.words:
                out.append((PROG, n, 0, lane.words))
        sel = [self.pins.get(i, (31, 0)) for i in range(15)]
        words = [sum(sel[3 * k + j][0] << 5 * j for j in range(3)) for k in range(5)]
        words.append(sum(sel[7 + i][1] << 2 * i for i in range(8)))
        out.append((PINS, 0, 0, words))
        if start:
            out.append((CTL, 0, 0, [self.run_mask()]))
        return out

    def run_mask(self):
        return sum(1 << n for n, lane in self.lanes.items() if lane.words)


def header(write, space, lane=0, addr=0):
    return write << 15 | space << 12 | lane << 8 | addr


if __name__ == "__main__":
    try:
        prog = Program(open(sys.argv[1]).read())
    except (AsmError, OSError) as e:
        sys.exit(f"{sys.argv[1]}: {e}")
    except IndexError:
        sys.exit(__doc__)
    for space, lane, addr, words in prog.frames():
        print(" ".join(f"{w:04x}" for w in [header(1, space, lane, addr)] + words))
