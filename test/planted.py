# SPDX-License-Identifier: Apache-2.0
"""How many bugs would the tests notice? Changes one operator or constant in the chip at a time, picked at random,
and runs the lockstep test; what gets past it meets the proofs, then all protocol tests. Usage: python planted.py [bugs=40] [seed=1] [jobs=3]"""
import concurrent.futures
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SWAPS = [("==", "!="), ("!=", "=="), (" & ", " | "), (" | ", " & "), (" ^ ", " & "), ("~", ""), ("1'b0", "1'b1"),
         ("1'b1", "1'b0"), (" + ", " - "), (" - ", " + "), ("&&", "||"), ("||", "&&"), ("5'd20", "5'd19"),
         ("5'd1", "5'd2"), ("12'd1", "12'd2"), ("[7:1]", "[6:0]"), ("sr[0]", "sr[1]"), ("crc[31]", "crc[30]")]


def places():
    for name in ("lane.v", "host_spi.v", "fifo4.v", "project.v"):
        text = (HERE.parent / "src" / name).read_text()
        for n, line in enumerate(text.splitlines()):
            code = line.split("//")[0]
            if not re.search(r"<=|=|\(", code) or re.match(r"\s*(\*|/\*|`|parameter|localparam|for)", code) \
                    or "_unused" in code or "A_BIST" in code:
                continue
            for old, new in SWAPS:
                for m in re.finditer(re.escape(old), code):
                    yield name, n, m.start(), old, new


def run(cmd, cwd, **env):
    # every test has its own limit in simulated time, so nothing runs for ever
    return subprocess.run(cmd, cwd=cwd, env={**os.environ, "PWD": str(cwd), **env}, capture_output=True, text=True)


def judge(bug):
    name, n, col, old, new = bug
    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        shutil.copytree(HERE.parent / "src", root / "src")
        shutil.copytree(HERE.parent / "formal", root / "formal", ignore=shutil.ignore_patterns("splice_*"))
        path = root / "src" / name
        lines = path.read_text().splitlines()
        lines[n] = lines[n][:col] + new + lines[n][col + len(old):]
        path.write_text("\n".join(lines) + "\n")
        what = f"{name}:{n + 1} {old.strip()} -> {new.strip() or 'removed'}: {lines[n].strip()[:90]}"

        def passes(modules):
            xml = root / "r.xml"
            xml.unlink(missing_ok=True)
            r = run(["make", f"SRC_DIR={root}/src", f"SIM_BUILD={root}/b", f"COCOTB_RESULTS_FILE={xml}",
                     f"COCOTB_TEST_MODULES={modules}", "PLUSARGS=+nodump", "FST="], HERE, SEEDS="10")
            if not (root / "b" / "sim.vvp").exists():
                raise SystemExit(f"does not build: {what}\n{r.stderr[-500:]}")
            return xml.exists() and not re.search("<failure|<error", xml.read_text())
        if not passes("test"):
            return "lockstep", what
        if run(["sby", "-f", "splice.sby"], root / "formal").returncode:
            return "proofs", what
        if not passes("test_protocols,test_inline,test_debug,test_can,test_usb,test_later"):
            return "protocol tests", what
        return "MISSED", what


if __name__ == "__main__":
    count, seed, jobs = (int(v) for v in (sys.argv[1:] + ["40", "1", "3"][len(sys.argv) - 1:]))
    bugs = random.Random(seed).sample(list(places()), count)
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        found = list(pool.map(judge, bugs))
    for verdict in ("lockstep", "proofs", "protocol tests", "MISSED"):
        print(f"{verdict}: {sum(v == verdict for v, _ in found)}")
    print(*(f"  {w}" for v, w in found if v == "MISSED"), sep="\n")
