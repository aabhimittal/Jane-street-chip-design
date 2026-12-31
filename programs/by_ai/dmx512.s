; Written by Nemotron 3 Ultra from docs/isa.md and two examples alone, try 1. Not edited.
; DMX512 transmitter, lane 0, output on uo1 idle high
; 60 MHz clock, 250 kbit/s = 240 clocks/bit, half = 120
.lane 0
.cfg lsb d0          ; LSB first, output high when stopped
.rate 250000         ; 250 kbaud, 4 us per bit cell
.pin uo1=d           ; drive uo1 from data output

packet:
    mov  sr fifo     ; wait for start code (byte 0)
    bit  25 zero     ; BREAK: 25 bits low = 100 us
    bit  4 one       ; MAB:   4 bits high = 16 us

    ; slot 0 (start code already in sr)
    bit  1 zero      ; start bit
    bit  8 shift     ; 8 data bits LSB first
    bit  2 one       ; 2 stop bits

    ; slot 1
    mov  sr fifo     ; wait for byte 1
    bit  1 zero
    bit  8 shift
    bit  2 one

    ; slot 2
    mov  sr fifo     ; wait for byte 2
    bit  1 zero
    bit  8 shift
    bit  2 one

    ; slot 3
    mov  sr fifo     ; wait for byte 3
    bit  1 zero
    bit  8 shift
    bit  2 one

    delay 5          ; inter-packet gap: 5 bits = 20 us (line held high)
    jmp  packet      ; next packet
