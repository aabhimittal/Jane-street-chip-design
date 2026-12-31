# Splice: a protocol chip that can sit inside a live bus

Most protocol emulators sit at the *end* of a wire. They pretend to be a sensor, or they pretend to be the controller
that reads one. Splice can do that, and it can also be cut into the *middle* of a working bus: traffic passes through
three clocks late, chosen bits change on the way, and the frame's checksum still comes out right.

    sensor ──MISO──▶ [ Splice: replaces the reading, repairs the CRC ] ──MISO──▶ controller

That makes it useful for questions an end-point emulator cannot answer. What does this controller do when *this*
sensor reports 85 °C, while everything else on the bus stays real?

An entry for the [Jane Street protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
for Tiny Tapeout's IHP 130 nm shuttle. **It has been simulated and proved, never built or measured.**

- **[Try it in your browser](https://splice-chip-demo.vercel.app)** ([same demo on Hugging Face](https://huggingface.co/spaces/abhimittal/splice-chip-demo)):
  move a thermometer and watch the chip replace or limit its reading in flight, keep a flash chip from being erased, light
  LEDs, and step through every program with each instruction explained in English
- [Programming guide and instruction set](docs/isa.md)
- [Example programs](programs), [assembler](tools/asm.py), [tests](test/README.md), [proofs](formal)

## The idea in one line

Every bit a lane puts on a wire follows

    out = (in AND pass) XOR edit

| pass | edit | Result |
|---|---|---|
| 1 | 0 | the bit goes through |
| 1 | 1 | the bit is flipped |
| 0 | v | the bit becomes v, whatever came in |

Generating a protocol is the case where `pass` is always 0. Being a wire is the case where `edit` is always 0. So
emulating and editing are not two machines. They are two settings of the same one, and a program can switch between
them from one bit to the next.

### Repairing a checksum without storing the frame

A CRC has to match the whole frame, but the chip has already sent the first half when it learns the second. Splice
never needs the frame. CRCs are linear: the CRC of (old frame XOR change) is the CRC of the old frame XOR the CRC of
the change. So the lane feeds only its *own changes* into its CRC register, starting from zero, and flips the
passing checksum wherever that register holds a 1.

It works like correcting a bank balance. You do not add up the whole history again; you add the correction.

Two things follow. The start value and final inversion that protocols disagree about cancel out. And a frame that
arrived damaged leaves damaged, because the correction is right but the original sum was wrong: real line errors
are never hidden.

## Architecture

- **Eight identical lanes**, each with its own 256-word program in an SRAM macro. A lane handles one direction of one
  signal. Neighbouring lanes can read each other's flag.
- **A bit-cell engine** in each lane: cells come from a timer or from the clock of the bus. One `bit` instruction
  drives, samples, updates the checksum, handles stuff bits and checks for lost arbitration, all in step with the cell.
  The other instructions prepare the next bit in between.
- **A host port** (SPI) loads programs, settings and pin routing, and exchanges bytes through a small FIFO per lane
  and direction.

The whole program for the SPI edit is ten instructions on the data lane and nine on a lane that watches for the
command:

    frame:  wait high e             ; e = flag of the watching lane
            load crc zeros
            load sr HIGH
            wait low e              ; it has seen the right command
            bit  8 shift feed=delta ; replace the high byte
            load sr LOW
            bit  8 shift feed=delta ; replace the low byte
            bit  8 xcrc             ; repair the CRC
            bit  1 pass
            jmp  frame

## What runs on it

| Protocol | Lanes | Instructions | Judged by |
|---|---|---|---|
| UART, both directions | 2 | 15 | `cocotbext-uart`, sigrok |
| SPI controller, modes 0 to 3 | 1 | 11 | `cocotbext-spi`, sigrok |
| SPI device, modes 0 to 3 | 1 | 15 | `cocotbext-spi`, sigrok |
| I2C controller and device | 1 each | 44, 25 | `cocotbext-i2c`, sigrok |
| JTAG and SWD adapters | 2, 1 | 7, 40 | target models written for this project, sigrok |
| CAN, with arbitration and acknowledge | 2 | 67 | sigrok |
| Low-speed USB, IN endpoint | 1 | 57 | sigrok, host model written for this project |
| WS2812 LED strip | 1 | 7 | sigrok |
| 1-Wire controller, reading a sensor's serial number | 1 | 21 | sigrok, device model written for this project |
| **Inline** SPI sensor, CRC-8 | 2 | 19 | sigrok and a gapless controller written for this project |
| **Inline** SPI limiter: a reading cannot leave a set range, CRC-8 | 2 | 121 at most | sigrok and the same controller |
| **Inline** SPI flash guard: "write enable" arrives as "write disable" | 1 | 17 | sigrok, flash model written for this project |
| **Inline** I2C sensor, CRC-8 | 2 | 27 | `cocotbext-i2c`, sigrok |
| **Inline** Modbus over UART (8N1), CRC-16 | 1 | 46 | `cocotbext-uart`, sigrok |
| DMX512, MDIO writes, PS/2 keyboard, I2S audio, [written by an AI model](#can-someone-else-program-it) | 1 each | see [`by_ai`](programs/by_ai) | sigrok |

Not covered: CAN error frames, USB control transfers and therefore enumeration, Ethernet.

**The protocols it was not designed for.** WS2812 and 1-Wire were written after the design was complete, and no line of
hardware changed for them. Neither looks like the serial buses the chip was built around: one codes bits as pulse widths,
the other as time slots on a single open-drain wire. They run on the final gates all the same. JTAG and SWD also needed
no change to the lanes. CAN and USB did: they led to three changes while the design was still open.

**Two uses it was not designed for.** Both came last, again without touching the hardware:

- *Limiting a number while it is still arriving.* The chip has to send the first bit of a reading before it knows the
  rest, so how can it tell that the number will be too high? The way you find a word in a dictionary: compare letter by
  letter, and the first difference decides. While the bits equal those of a limit, the smaller (or larger) one goes out.
  After the first difference every bit is copied, from the line or from the limit. `tools/limit.py LOW HIGH` writes the
  program. The controller behind it gets no reading outside the range, whatever the sensor says.
- *Guarding a flash chip.* A flash erases and programs only after the command "write enable", 06. Forcing one bit turns it
  into 04, "write disable". Reading works as before. `programs/flash_guard.s` covers flashes used on one data line that
  follow this common command set; a flash that also accepts 50 for its status register is not covered for that register.

### Can someone else program it?

A flexible chip is of little use if only its author can program it. So AI models that had never seen the chip got
[the programming guide](docs/isa.md), two example programs and a description of a new protocol: no hardware, no model, no
tests. After a wrong answer they saw what sigrok read from the pins, and could try again.

| Protocol | Nemotron 3 Ultra | Qwen4 35B |
|---|---|---|
| DMX512, stage lighting | works, 1st try | works, 1st try |
| MDIO, control of an Ethernet PHY | works, 3rd try | no answer |
| PS/2 keyboard | works, 3rd try | no answer |
| I2S, digital audio | 5 wrong tries; with the corrected guide it works, 4th try | no answer |
| LIN, car bus with a computed checksum | 5 wrong tries, 10 more with the corrected guide | no answer |

"No answer" means no program within ten minutes, five times in a row; one of those twenty tries ended with a broken
connection. Left out is a first run that our script cut short after two wrong PS/2 tries and one wrong I2S try.

The failures were worth more than the successes. The guide never said that registers hold 8 bits and that `add` drops the
carry, so the first LIN programs looked for a carry that cannot be there. It says so now, and later programs computed the
checksum correctly. Two of them failed only because they began a frame before the host had supplied its bytes, which our
first feedback did not make clear; a last run with better feedback failed as well. LIN does fit the chip: a program of our
own with 54 instructions passes the same check. Two models and five protocols are an anecdote, not a benchmark.

The programs that work are in [`programs/by_ai`](programs/by_ai), unedited, and run on the Verilog in `test/test_guide.py`.

## Verification

**Every clock against a model.** `tools/model.py` is a separate description of the chip in Python. Random programs and
random pin activity run on both, and all pins and the lane registers a program can see must agree on every clock.

**Judges that share no code with the chip.** A model written by the same author can repeat the author's mistake. So
protocol output is also read by sigrok's decoders and by published device models. This caught what the model could
not: in USB, clock recovery followed the lane's *own* output, bits came out 7% too long, and chip and model agreed
perfectly. sigrok reported an unknown packet.

**Proofs on the Verilog** ([formal/](formal), a few seconds):

| Proved | For |
|---|---|
| An unedited line is a pure delay | every program that only passes bits, on push-pull lines in wire mode |
| The outgoing checksum is valid exactly when the incoming one was | every edit, frame length, start value and polynomial up to 32 bits, on lines without stuffing or line coding, also with bits in between that the checksum does not cover |
| The two halves of a cut I2C line never hold each other low and no echo circulates | every input, with the shortest waiting time the guide allows, a rise time of 12 clocks and clean edges. One clock less fails |
| An open-drain pin is never driven high | the whole chip, every state |
| The limiter sends the number, the low limit or the high limit, whichever is right | every number, every pair of limits, every width. [`formal/limiter.py`](formal/limiter.py) walks the eight states that comparing can be in, instead of trying 2^48 combinations; it also checks 3,005 finished programs that way. This one is about the programs, not the Verilog |

A `cover` run shows that the checksum proof is not empty, and breaking the design on purpose makes each proof fail.

**Planted bugs.** `test/planted.py` changes one operator or constant at random and asks whether anything notices. Each
round took 40 new bugs, and the misses then improved the tests:

| Round | Found | What the misses were |
|---|---|---|
| 1 | 38 | one gap in the tests, now closed; one harmless |
| 2 | 38 | no test ever read a program back. Writing that test uncovered a real fault: the host received every program word one position late. The other miss only writes a word to an empty memory during reset |
| 3, after the review below | 35 | an unused status bit nobody compared, and a memory setting whose alarm the simulator ignored, both now tested. The other three are reset values that are always replaced before they are used |

**An independent review** of the finished chip, by a fresh AI agent that had not seen it being made, found what all of
this had missed: the inline I2C edit did not work at a real 400 kHz. A waiting time was fixed in hardware at 1 µs, too
long for a fast bus and too short for a slow one. The test had passed because the published I2C model runs at half the
speed it is given. The waiting time is now programmable, the tests use real bus speeds, slow edges and late sensors,
and the proof covers slow edges too. The review also led to fixes in the host port, two programs and the assembler.

**Faults the tests found in this design**, besides the USB one: two halves of a cut I2C line keeping each other low
for ever, an echo circulating between them, and a FIFO read that raced a write.

## Layout

[Picture of the layout](https://aabhimittal.github.io/Jane-street-chip-design/gds_render.png) ·
[3D viewer](https://gds-viewer.tinytapeout.com/?pdk=ihp-sg13cmos5l&model=https%3A%2F%2Faabhimittal.github.io%2FJane-street-chip-design%2Ftinytapeout.oas)
(about 96,000 cells: use a computer with a graphics card and give it a minute)

Built with the Tiny Tapeout flow on 8x4 tiles, half full: 28,683 cells and eight 256x16 SRAMs.

| Check | Result |
|---|---|
| Routing, antenna, layout against netlist | no violations |
| Setup time to spare, at 62.5 MHz | 0.8 ns slow corner (1.08 V, 125 °C), 5.3 ns typical |
| Hold time to spare | 0.10 ns fast corner (1.32 V, -40 °C), 0.27 ns typical |
| Tiny Tapeout precheck | passes |
| Protocol tests on the final gates, without wire delays | all 55 pass, whether flip-flops power up as 0, as 1 or as a random mix |

Not perfect: 54 pins see slower edges and 20 cells drive more load than the library recommends. 48 of those pins are
SRAM data inputs, which are steady long before they are used.

At first eight lanes did not route: thousands of conflicts that no longer went down. The cause was not the size of the
design. Metal2, the layer that holds every cell pin, also carried nearly all vertical wires, while Metal4 was 7% used.
Making Metal2 expensive for long wires (`GRT_LAYER_ADJUSTMENTS` in [src/config.json](src/config.json)) and leaving
space between cells solved it.

## Limits, from simulation

- Inline delay: three clocks, 34 to 50 ns at 60 MHz, plus the pads. The SPI edit above, which first has to recognise a
  command, is correct up to 4.5 MHz without pauses.
- On I2C each half of the cut line rises on its own, so a released bit needs two rise times plus 70 ns. At 400 kHz that
  is tested with 200 ns; the 300 ns the standard allows do not fit with every controller.
- An edit can only depend on bits that have already passed, and can never change the length of a frame. That excludes
  edits on lines with stuff bits; the assembler refuses them.
- Attached in the middle of a UART frame, the chip may damage that one frame.

## Run it

    pip install -r test/requirements.txt        # and Icarus Verilog, sigrok-cli
    make -C test
    python3 tools/asm.py programs/uart.s        # the words to send to the chip
    python3 tools/limit.py 0x3b14 0xbe40        # a program that keeps a reading between two limits
    cd formal && sby -f splice.sby              # OSS CAD Suite

## Earlier work

Changing bus traffic in line is not new. NCC Group's [TPM Genie](https://github.com/nccgroup/TPMGenie) does it on I2C
with a microcontroller, and updating a checksum from the change alone is how routers treat IP headers
([RFC 1624](https://www.rfc-editor.org/rfc/rfc1624)). Another entry in this contest, JANUS, is announced as an
interposer; on 28 December 2026 its repository held no design yet. What this project adds is one bit rule that covers
both emulating and editing, and an in-flight CRC repair that is proved for every polynomial up to 32 bits.

Built on Tiny Tapeout's IHP template and SRAM example, including Ken Pettit's power-stripe step (Apache-2.0).

## Use of AI

Claude Code wrote the Verilog, model, assembler, tests, proofs and documents, working from the contest announcement
and choices made by the entrant. That is why the verification leans on judges that do not come from the same author:
third-party decoders and device models, a proof engine, and planted bugs.

Licence of the design and its documentation: Apache-2.0, see [LICENSE](LICENSE).
