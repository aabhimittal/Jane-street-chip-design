## How it works

Splice is a programmable protocol chip that can also sit *inside* a live bus. Eight identical lanes each run a small
program from their own 256x16 SRAM. A lane handles one signal direction: it can generate a protocol (UART, SPI, I2C),
receive one, or pass a line through with a fixed delay and edit chosen bits on the way.

Every output bit follows one rule: `out = (in AND pass) XOR edit`. Passing, flipping, forcing and generating a bit are
four settings of the same two control bits. To keep a frame's CRC valid after an edit, the lane computes the CRC of
its own edits only and XORs that onto the checksum as it passes.

## How to test

Programs and lane settings are loaded over the host SPI port (mode 0, 16-bit words, SCK at most one eighth of the
clock). `python3 tools/asm.py programs/uart.s` prints the words to send. `make -C test` runs the tests.

## External hardware

A microcontroller as SPI host, and pull-up resistors on open-drain buses. The chip has only been simulated.
