; Written by Nemotron 3 Ultra from docs/isa.md and two examples alone, try 3. Not edited.
; PS/2 device transmitter (keyboard to host)
; Clock on uo2, data on uo1, both idle high (push-pull).
; 12 kHz clock (10-16.7 kHz), 11 bits/frame: start(0), 8 data LSB first, odd parity, stop(1).
; Data steady 5 us around falling clock edge (host reads at fall). Min 50 us between frames.
; Host bytes arrive in lane 0 FIFO. Chip clock 60 MHz.

.equ F_CLK 60000000

.lane 0
.cfg gen ret lvl1 lsb crcinv c0 d0  ; generate clock on c, return high, 1st half high, LSB first, invert CRC (odd parity), idle high
.half 2500 2500                     ; 12 kHz: 2500 clocks per half @60 MHz = 41.67 us, period 83.33 us
.pin uo1=d uo2=c                    ; data on uo1, clock on uo2
.poly 1 1                           ; parity polynomial: x+1 (width 1, value 1)

send:
    mov  sr fifo                    ; wait for byte from host, load into shift register
    load crc zeros                  ; reset CRC (parity) register
    bit  1 zero                     ; start bit (0)
    bit  8 shift feed=out           ; 8 data bits LSB first from sr, feed to CRC
    bit  1 crc                      ; parity bit (CRC bit, inverted by crcinv -> odd parity)
    bit  1 one                      ; stop bit (1)
    delay 1                         ; inter-frame gap: 1 cell = 83.3 us > 50 us
    jmp  send
