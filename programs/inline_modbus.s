; Inline on a UART carrying Modbus RTU: replaces the register value in the answers of one meter and
; repairs the CRC-16. Meter side ui3, controller side uo1. Everything else passes unchanged.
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
        bit  1 pass
        wait fall a align
        bit  1 pass
        mov  sr y
        bit  8 shift feed=delta
        bit  1 pass
        wait fall a align
        bit  1 pass
        bit  8 xcrc
        bit  1 pass
        wait fall a align
        bit  1 pass
        bit  8 xcrc
        bit  1 pass
skip:   wait fall a align to=35 ; 3.5 characters of silence end a frame
        jmp  to frame
        call rest
        jmp  skip

byte:   wait fall a align to=35
        jmp  to frame
rest:   bit  1 pass
        bit  8 pass samp
        bit  1 pass
        ret
