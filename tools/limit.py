#!/usr/bin/env python3
"""`limit.py LOW HIGH` prints a program that keeps a 16-bit reading on a live SPI bus inside LOW..HIGH.

The number is limited while it arrives, top bit first, with no wait for the rest of it. As long as the bits equal those
of a limit, the outgoing bit is the smaller (or larger) of the two. At the first difference it is settled which number
is larger, and every later bit is copied from the line or from the limit. The checksum is repaired as in any edit.
"""
import sys

WIDTH = 16
HEAD = """\
; Inline on an SPI bus (mode 0): keeps the 16-bit reading of a sensor within {low:#06x}..{high:#06x} and repairs its CRC-8.
; Written by tools/limit.py. Wiring and frame are those of inline_spi_sensor.s. Readings count as unsigned.
.equ COMMAND 0xe3

.lane 0                         ; MISO
.cfg wire ext gate
.poly 8 0x31
.in a=ui3 b=ui4 e=flag1
.pin uo1=d
frame:  wait high e
        load crc zeros
        wait low e
"""
TAIL = """\
fix:    bit  8 xcrc
        bit  1 pass
        jmp  frame

.lane 1                         ; watches MOSI and CS for the command
.cfg ext gate
.in a=ui5 b=ui4 e=ui6
idle:   set  fl=1
        wait high e
        wait low e
        bit  8 one samp
        match sr COMMAND
        jmp  !eq idle
        set  fl=0
        wait high e
        jmp  idle
"""
# what is known so far: the number equals both limits, low alone, high alone, or is settled
SAYS = dict(both="equal to both limits so far", low="equal to the low limit so far, below the high one",
            high="equal to the high limit so far, above the low one", free="inside: copy the rest",
            under="too low: send the low limit", over="too high: send the high limit")


def rule(state, l, h):
    """(action, state after a 1, state after a 0) for one bit, given the bits of the two limits."""
    fixed = ("zero", "one")
    if state == "both":
        return ("pass", "high", "low") if l != h else (fixed[l], "both" if h else "over", "under" if l else "both")
    if state == "low":
        return ("one", "low", "under") if l else ("pass", "free", "low")
    if state == "high":
        return ("pass", "high", "free") if h else ("zero", "over", "high")
    return ({"under": fixed[l], "over": fixed[h]}.get(state, "pass"), state, state)


def limit(low, high):
    if not 0 <= low <= high < 1 << WIDTH:
        raise ValueError(f"the limits must satisfy 0 <= low <= high < {1 << WIDTH}")
    bit = lambda n, i: n >> WIDTH - 1 - i & 1
    reach = [{"both"}]
    for i in range(WIDTH - 1):
        reach.append({s for state in reach[i] for s in rule(state, bit(low, i), bit(high, i))[1:]})
    used = {(s, i) for s in SAYS for i in range(WIDTH) if s in reach[i]}
    out = []
    for state in SAYS:
        for i in range(WIDTH):
            if (state, i) not in used:
                continue
            action, one, zero = rule(state, bit(low, i), bit(high, i))
            first = (state, i - 1) not in used
            out.append(f"{state}{i}: ".ljust(8) + f"bit  1 {action} feed=delta" + f"      ; {SAYS[state]}" * first)
            if i == WIDTH - 1:
                out.append("        jmp  fix")
                continue
            for cond, to, other in (("a", one, zero), ("!a", zero, one)):
                if one != zero and to != state and (state, to) != ("both", "low"):       # low1 follows both0, and so on
                    out.append(f"        jmp  {cond} {to}{i + 1}")
    return HEAD.format(low=low, high=high) + "\n".join(out) + "\n" + TAIL


if __name__ == "__main__":
    try:
        print(limit(*(int(v, 0) for v in sys.argv[1:3])), end="")
    except (TypeError, ValueError) as e:
        sys.exit(f"{e}\n{__doc__}")
