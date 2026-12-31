# Splice programming guide

Splice has eight identical lanes. Each lane runs its own program of up to 256 words of 16 bits and handles one
signal direction. Complete examples are in [`programs/`](../programs); `tools/asm.py` is the assembler.

## The bit cell

Everything happens in bit cells. A cell has two events:

- **DRIVE**, the start of the first half: the lane decides what to put on the wire.
- **SAMPLE**, the start of the second half: the lane reads the wire.

Cells come from the lane's own timer (`.rate`, `.half`) or from the levels of a clock pin (`.cfg ext`). A timer cell
starts when a `bit` needs one and cells follow each other without a gap as long as the next `bit` is ready in time.
Every instruction takes two clocks; `bit`, `wait` and FIFO moves then take as long as they need. After `wait ... align`
the next `bit` has to start within the first half of the cell.

Inputs reach the lane two to three clocks after the pin. A lane that generates the clock and reads an answer therefore
needs it on the pin about 50 ns before SAMPLE.

## The one rule

    out = (in AND pass) XOR edit

| Action | pass, edit | Puts on the wire |
|---|---|---|
| `pass` | 1, 0 | the incoming bit |
| `flip` | 1, 1 | the incoming bit, inverted |
| `zero`, `one` | 0, 0 or 1 | a fixed bit |
| `shift` | 0, sr | the next bit of the shift register |
| `xshift` | 1, sr | the incoming bit, inverted where the shift register holds a 1 |
| `crc` | 0, crc | the next bit of the checksum register |
| `xcrc` | 1, crc | the incoming bit, inverted where the checksum register holds a 1: the repair |

An action stays in force until the next `bit` drives. End an edit with `bit 1 pass` or `set pass`.

## Instructions

`bit` is the only instruction that touches the wire in step with the cells.

### bit n action [samp] [feed=in|out|delta] [chk] [stuff] [rel]

Handles n bits, 1 to 32.

| Option | Effect |
|---|---|
| `samp` | shifts each incoming bit into `sr` |
| `feed=in`, `feed=out` | feeds the incoming or the outgoing bit to the checksum |
| `feed=delta` | feeds incoming XOR outgoing: the checksum of the edits alone |
| `chk` | sets `ne` if the wire differs from what the lane would send. With `crc` it checks a received checksum |
| `stuff` | counts equal bits and inserts or removes stuff bits (`.cfg can` or `usb`), including one after the last bit |
| `rel` | once `ne` is set, sends only ones: lost arbitration |

With `.cfg gate` the instruction ends early while input `e` is high, with `.cfg startstop` when `a` changes while `b`
is high. An instruction that ended early sets `to` and leaves the edit off; a complete one clears `to`.

### The others

The registers `sr`, `x` and `y` hold 8 bits. `add` drops the carry, and no flag tells that there was one. `match` compares
unsigned numbers.

| Instruction | Effect |
|---|---|
| `wait low\|high\|fall\|rise\|edge a\|b\|e [align] [to=n]` | waits for a level or an edge. `align` starts a new cell at that moment. After n cells (1 to 63) it gives up and sets `to` |
| `delay n` | waits n cells; `delay 0` waits for the end of the current one |
| `set d=, c=, x=, oe=, fl= [clear] [pass]` | sets outputs. `clear` clears `ne`, `to` and the stuffing count, `pass` ends an edit |
| `load sr\|x\|y\|fifo n`, `load crc ones\|zeros` | loads a constant |
| `add sr\|x\|y n` | adds a constant |
| `mov`, `add`, `xor`, `and` *dst src* `[nb]` | between `sr`, `x`, `y`, `fifo` and `crc` (as a source: its top byte; shorter checksums sit at its top, a single parity bit reads as 0x80). Waits for the FIFO; with `nb` it does not wait but sets `to` if nothing moved |
| `match sr\|x\|y [>=] n [and]` | sets `eq` to the result; with `and` only if it was already set |
| `jmp [cond] label` | `eq ne to a b e`, each also with `!` except `to`; `x--` and `y--` jump and count down unless zero; `empty` and `full` test the FIFOs |
| `call label`, `ret` | one level deep |
| `jmpsr` | jumps to the address in `sr` |
| `halt`, `nop` | stops until the host restarts the lane; does nothing for two clocks |

### Encoding

| | 15 | 14 to 0 |
|---|---|---|
| bit | 1 | n[14:10], 0 is 32; action[9:7]; samp[6]; feed[5:4] none, in, out, delta; chk[3]; stuff[2]; rel[1]; 0 |
| nop | 0 | 000, 0 |
| wait | 0 | 001; low, high, fall, rise, edge[11:9]; a, b, e, none[8:7]; align[6]; to[5:0] |
| set | 0 | 010; mask fl, oe, x, c, d[11:7]; clear[6]; values in the same order[5:1]; pass[0] |
| jmp | 0 | 011; condition[11:8] always eq !eq ne !ne to a !a b !b e !e x-- y-- empty full; address[7:0] |
| load, add | 0 | 100; destination[11:9] sr x y fifo crc; add[8]; constant[7:0] |
| mov and others | 0 | 101; destination[11:9]; source[8:6]; mov, add, xor, and[5:4]; nb[3]; 0 |
| match | 0 | 110; sr, x, y[11:10]; >=[9]; and[8]; constant[7:0] |
| call, ret, halt, jmpsr | 0 | 111; which[11:8]; address[7:0] |

Actions are numbered as in the table above: pass flip zero one shift xshift crc xcrc.

## Directives

| Directive | Meaning |
|---|---|
| `.lane n` | the code that follows belongs to lane n |
| `.equ NAME value`, `.clock hz` | a constant; the chip clock, 60 MHz unless given |
| `.rate bps [sample %]`, `.half t1 t2` | cell timing from a bit rate or in clocks, 2 to 4096 each |
| `.poly width value` | checksum polynomial, 1 to 32 bits, written without its highest term: `.poly 8 0x31` is x⁸+x⁵+x⁴+1, `.poly 1 1` a parity bit |
| `.in a= b= e=` | input selection: `ui3` to `ui7`, `uio0` to `uio7`, `zero`, `flag1` and `flag2` (`fl` of lane n^1 and n^2) |
| `.pin uo1=d uio0=d:od` | routes `d`, `c`, `x` or `low` to a pin. `uio` pins: always driven, `:oe` only while `oe` is 1, `:od` only ever pulled low |
| `.cfg flags` | see below |

| Flag | Bit | Effect |
|---|---|---|
| `ext` | 36 | cells follow clock input `b` |
| `lvl1` | 37 | the clock level during the first half |
| `gen`, `ret` | 39, 38 | generate a clock on `c`; return it to its first level after each bit |
| `stretch` | 40 | sample only once `b` has really risen (I2C clock stretching) |
| `wire` | 41 | inline: the output follows the input every clock. For buses with a clock |
| `retimed` | 42 | inline: the output changes at SAMPLE, half a cell later and without glitches. For UART |
| `lsb` | 43 | least significant bit first |
| `nrzi`, `manch` | 44, 51 | line coding |
| `resync`, `fallsync` | 45, 46 | input edges, or only falling ones, restart the cell. Off while `oe` is 1: that would be the lane's own echo |
| `opendrain` | 47 | the pair of lanes n and n^1 joins the two halves of a cut open-drain line |
| `crcinv` | 48 | sends the checksum inverted |
| `can`, `usb` | 49, 50 | stuffing after 5 equal bits, or after 6 ones |
| `diff` | 52 | `c` carries the complement of `d` |
| `c0`, `oe0`, `d0` | 53 to 55 | output values while the lane is stopped |
| `gate`, `startstop` | 56, 57 | what ends a `bit` early |
| `hold` | 58 | `d` changes 20 clocks after DRIVE (I2C data hold time) |

While a lane is stopped a `wire` lane keeps passing its input on, but a `retimed` lane drives `d0`, which blocks the
line. `resync` cannot receive `manch`: the edge between two equal bits would restart the cell.

The assembler refuses settings given twice or excluding each other, `feed=delta` outside an inline lane, and edits on
an inline lane with bit stuffing: they could change the number of stuff bits, and an inline lane cannot make a frame
longer.

## Joining the halves of a cut open-drain line

On a line like I2C's SDA both sides may pull low, so two lanes work back to back, one per direction, each with
`.cfg wire opendrain`. When one lane pulls its side low, the other sees that low too and must not send it back. It
ignores its input until the line has read high again. If the line stays low for the first `.half` time, a device must
be holding it, and the low is passed on.

That time has to fit the bus, with rise the time a released line takes to read high:

- at least rise + 3 clocks, or the lanes answer each other's lows for ever. `formal/pair.v` proves the rule and that
  one clock less breaks it;
- as short as that allows, because an acknowledge directly after a 0 from the other side arrives this much later.

Each half rises on its own, so a released bit needs two rise times plus 70 ns to get through. All of it has to fit into
the low time of the clock: at 400 kHz keep the rise of each half below about 250 ns. Slow edges that bounce around the
input threshold are not filtered.

## Editing a frame and keeping its checksum valid

1. `load crc zeros` before the frame.
2. Edit with `feed=delta`. From the first edit up to the checksum every bit needs it, passed ones too
   (`bit 8 pass feed=delta`), because the register has to move on with the frame.
3. Over the checksum field use `bit <width> xcrc`.

The register then holds the checksum of the change, whatever start value or final inversion the protocol uses. A frame
that arrived with a bad checksum also leaves with a bad one, so real line errors stay visible. `formal/` proves this
for every edit, frame length, start value and polynomial up to 32 bits, on lines without stuffing or line coding. Start,
stop and acknowledge bits that the checksum does not cover pass without `feed`.

A lane cannot change a bit it has to read first: rules match what has passed and edit what follows.

## Host port

SPI mode 0, chip select active low, 16-bit words, most significant bit first, SCK at most one eighth of the clock.
The first word is `write[15] space[14:12] lane[11:8] address[7:0]`; data words follow and the address counts up,
except in FIFOs. Answers appear on `uo0` two to three clocks after SCK falls, so at one eighth the host has about one
clock to read them; use a tenth if its timing is not known.

| Space | Content |
|---|---|
| 0 | program memory. Only while the lane is stopped |
| 1 | lane configuration, six words, least significant first: t1-1, input a \| t2-1, input b \| input e, flags \| flags \| polynomial high \| low |
| 2 | pin routing: five words of three selectors of 5 bits, `lane[4:2] signal[1:0]`, for uo1 to uo7 and uio0 to uio7; then two mode bits per uio pin: input, driven, `oe`, open drain |
| 3 | FIFOs, four bytes each way. Write: a byte for the lane. Read: `byte valid[15] bytes to lane[13:11] bytes to host[10:8] byte[7:0]`. Reading takes the byte out, except from address 0x80 up. A byte written to a full FIFO is lost; only reset empties them |
| 4 | write: one run bit per lane. Read: `halted 0 own joined oe eq ne to` and the program counter |

`python3 tools/asm.py programs/uart.s` prints these words for a program.

## Limits

- An inline lane adds three clocks (50 ns) plus the pads. An SPI controller has to allow for that when it samples.
- Attached in the middle of a UART frame, the lane may damage that one frame.
- On a clocked bus the output of an inline lane can show a short false pulse, from about three clocks after the edge
  that ends a bit until the sender's next bit has arrived: the edit has moved on, the passing bit has not. The receiver
  samples at the other edge. Do not use such an output where every edge counts; `retimed` avoids it.
- Programs and settings live in the chip's SRAMs and registers. After a reset, a power cycle or the selection of another
  design on the shuttle chip, load them again.
- Rules act on whole bits and never change the length of a frame.
- With `ext` a `bit` waits for the clock without limit. If a clock can stop in the middle of a frame, put a
  `wait ... to=` before each bit.
