# Tests

Needs Icarus Verilog, `sigrok-cli` and `pip install -r requirements.txt`. Run with `make`.

| File | Checks |
|---|---|
| `test.py` | Random programs and pin activity on all eight lanes. Pins and lane registers are compared with `tools/model.py` on every clock. `SEEDS=100 FIRST=500 make` runs other seeds |
| `test_protocols.py` | The programs in `programs/`, talking to third-party device models (`cocotbext`) and read back by sigrok's decoders |

Run one group with `COCOTB_TEST_FILTER=i2c make`. `GATES=yes` runs on the netlist from a layout run, copied to
`gate_level_netlist.v`; the register comparison is skipped there.
