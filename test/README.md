# Tests

Needs Icarus Verilog, `sigrok-cli` and `pip install -r requirements.txt`. Run with `make`.

| File | Checks |
|---|---|
| `test.py` | Random programs and pin activity on all eight lanes. Pins and lane registers are compared with `tools/model.py` on every clock. `SEEDS=100 FIRST=500 make` runs other seeds |
| `test_protocols.py` | The programs in `programs/`, talking to third-party device models (`cocotbext`) and read back by sigrok's decoders |
| `test_inline.py` | The chip inside a live SPI, I2C and Modbus link: one reading changes, the checksum stays valid, everything else passes unchanged, and an upstream error stays visible |
| `test_debug.py` | JTAG and SWD adapters against small target models |
| `test_can.py` | CAN node: sending, receiving with a clock error, losing arbitration |
| `test_usb.py` | Low-speed USB endpoint: reports, NAK, lost handshake, host clock off by 1.5% either way |
| `test_later.py` | Written after the design was complete: WS2812 LEDs, a 1-Wire bus, limiting a reading in flight, guarding an SPI flash |
| `test_guide.py` | Programs that AI models wrote from `docs/isa.md` alone |

Run one group with `COCOTB_TEST_FILTER=i2c make`. `GATES=yes` runs on the netlist from a layout run, copied to
`gate_level_netlist.v`; the register comparison is skipped there. It needs Icarus Verilog 13: older versions
ignore the delayed signals in the cell models, and every flip-flop stays undefined.
`POWER_UP=1` starts all flip-flops and latches at 1 instead of 0; the result must not depend on it.
