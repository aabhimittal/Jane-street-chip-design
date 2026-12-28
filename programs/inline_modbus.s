; Inline on a UART carrying Modbus RTU: replaces the register value in the answers of one meter and
; repairs the CRC-16. Meter side ui3, controller side uo1. Everything else passes unchanged.
; For 8N1 and 8N2 only: with a parity bit (8E1, the default of the Modbus standard) every byte would be damaged.
; Answer: unit, function 4, byte count 2, value high, value low, CRC low, CRC high.
; The host sends the value, high byte first, and can change it at any time.
.equ BAUD 115200
.equ UNIT 1

.lane 0
.cfg retimed lsb d0
.rate BAUD
.poly 16 0x8005
.in a=ui3
.pin uo1=d
        mov  x fifo
        mov  y fifo
frame:  load crc zeros
        jmp  empty first
        mov  x fifo             ; new value
        mov  y fifo
first:  wait fall a align
        call rest
        match sr UNIT
        jmp  !eq skip
        call byte
        match sr 4
        jmp  !eq skip
        call byte
        match sr 2
        jmp  !eq skip
        wait fall a align
        bit  1 pass
        mov  sr x
        bit  8 shift feed=delta
        call stop
        wait fall a align
        bit  1 pass
        mov  sr y
        bit  8 shift feed=delta
        call stop
        wait fall a align
        bit  1 pass
        bit  8 xcrc
        call stop
        wait fall a align
        bit  1 pass
        bit  8 xcrc
        call stop
skip:   wait fall a align to=35 ; 3.5 characters of silence end a frame
        jmp  to frame
        call rest
        jmp  skip

byte:   wait fall a align to=35
        jmp  to frame
rest:   bit  1 pass
        bit  8 pass samp
stop:   bit  1 pass
        wait high a             ; after a break the line is still low here
        set  d=1
        ret
