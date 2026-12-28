#!/usr/bin/env python3
"""variant.py <lanes> <json>: change the number of lanes and layout settings in src/, for layout trials."""
import json
import pathlib
import re
import sys

src = pathlib.Path(__file__).resolve().parent.parent / "src"
lanes, settings = int(sys.argv[1]), json.loads(sys.argv[2])
top = src / "project.v"
text, n = re.subn(r"(?m)^`define LANES \d+", f"`define LANES {lanes}", top.read_text())
assert n == 1 and 1 <= lanes <= 8
top.write_text(text)
config = json.loads((src / "config.json").read_text())
for macro in config["MACROS"].values():
    macro["instances"] = {k: v for k, v in macro["instances"].items() if int(re.search(r"\[(\d)\]", k)[1]) < lanes}
config.update(settings)
(src / "config.json").write_text(json.dumps(config, indent=2) + "\n")
