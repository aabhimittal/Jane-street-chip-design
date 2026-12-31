#!/usr/bin/env python3
"""Proves the limiter of tools/limit.py by walking its states instead of trying numbers.

A number read top bit first has, against a limit, only three states: equal so far, smaller, larger. So all numbers and
all limits together form one small graph, whatever the width. The walk visits every state that can occur and compares
the bits sent so far with those of the right answer.
"""
import pathlib
import random
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "tools"))
import limit  # noqa: E402

START = (0, 0, 0, True, True, True)     # number to low, number to high, low to high; sent bits equal number, low, high


def step(seen, action, v, l, h):
    """The comparisons after one more bit."""
    vl, vh, lh, same_v, same_l, same_h = seen
    out = {"pass": v, "zero": 0, "one": 1}[action]
    return vl or v - l, vh or v - h, lh or l - h, same_v and out == v, same_l and out == l, same_h and out == h


def right(seen):
    vl, vh, _, same_v, same_l, same_h = seen
    return same_l if vl < 0 else same_h if vh > 0 else same_v


def every_limit(rule=limit.rule):
    """The rule, for every number, every pair of limits and every width. Returns how many states there are."""
    todo, known = [("both", START)], {("both", START)}
    while todo:
        state, seen = todo.pop()
        assert right(seen), (state, seen)
        for v, l, h in ((a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)):
            if (seen[2] or l - h) > 0:          # low above high: refused by limit()
                continue
            action, one, zero = rule(state, l, h)
            new = (one if v else zero, step(seen, action, v, l, h))
            if new not in known:
                known.add(new)
                todo.append(new)
    return len(known)


def program(text, low, high):
    """The jumps of a finished program, for every number. Returns how many states there are."""
    lines = text[text.index("wait low e"):text.index("fix:")].splitlines()[1:]
    lines = [re.match(r"(?:(\w+):)?\s*(.*?)\s*(?:;.*)?$", line).groups() for line in lines]
    label = {name: i for i, (name, _) in enumerate(lines)} | {"fix": None}
    layer, count = {(0, START)}, 0
    for i in range(limit.WIDTH - 1, -1, -1):
        after, l, h = set(), low >> i & 1, high >> i & 1
        for at, seen in layer:
            for v in (0, 1):
                new = step(seen, re.fullmatch(r"bit  1 (\w+) feed=delta", lines[at][1])[1], v, l, h)
                assert right(new), (low, high, lines[at], new)
                to = at + 1
                while to is not None and lines[to][1].startswith("jmp"):
                    *cond, name = lines[to][1].split()[1:]
                    to = label[name] if not cond or v == (cond == ["a"]) else to + 1
                after.add((to, new))
        layer = after
        count += len(layer)
    assert {to for to, _ in layer} == {None}, (low, high, "wrong number of bits")
    return count


if __name__ == "__main__":
    print(f"rule: right for every number, limit and width, {every_limit()} states")
    random.seed(1)
    top = (1 << limit.WIDTH) - 1
    pairs = [(0, 0), (0, top), (top, top), (top // 2, top // 2 + 1), (0x3b14, 0xbe40)]
    for _ in range(3000):                       # limits that agree in some leading bits, where the program is longest
        a, mask = random.randrange(top + 1), top >> random.randrange(limit.WIDTH)
        pairs.append(sorted((a, a & ~mask | random.randrange(top + 1) & mask)))
    most = max(program(limit.limit(*p), *p) for p in pairs)
    print(f"programs: {len(pairs)} pairs of limits right for every number, at most {most} states each")
