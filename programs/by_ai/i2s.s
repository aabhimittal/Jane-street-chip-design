; Written by Nemotron 3 Ultra from docs/isa.md and two examples alone, second run, try 4. Not edited.
.equ SCK_HZ 1500000

.lane 0
.cfg gen ret
.rate SCK_HZ
.pin uo1=d uo2=c uo3=x

; Idle: WS=1. Lead-in: at least one SCK cycle with WS=0 before first left bit.
start:
    set  x=1          ; WS=1 (idle)
    set  x=0          ; WS=0 for lead-in
    bit  1 zero       ; one lead-in clock, SD=0

loop:
    mov  sr fifo      ; left high byte (bits 15..8)
    bit  8 shift
    mov  sr fifo      ; left low byte (bits 7..0)
    bit  7 shift      ; send bits 7..1
    ; 8 nops to delay set x=1 until the falling edge (DRIVE) of bit 0
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    set  x=1          ; WS=1 for right channel (changes at fall of left bit 0)
    bit  1 shift      ; send bit 0 of left
    mov  sr fifo      ; right high byte
    bit  8 shift
    mov  sr fifo      ; right low byte
    bit  7 shift      ; send bits 7..1
    ; 8 nops to delay set x=0 until the falling edge (DRIVE) of bit 0
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    nop
    set  x=0          ; WS=0 for left channel (changes at fall of right bit 0)
    bit  1 shift      ; send bit 0 of right
    jmp  loop
