; I2C device at address ADDR. SDA uio0, SCL uio1. Works at any speed up to 400 kHz.
; Bytes written to it go to the host; bytes read from it come from the host (0xff when none wait).
.equ WRITE 0xa0                 ; address 0x50, write
.equ READ  0xa1

.lane 0
.cfg ext startstop d0 hold
.in a=uio0 b=uio1
.pin uio0=d:od
idle:   wait fall a
        jmp  !b idle            ; START is SDA falling while SCL is high
start:  bit  8 one samp
        jmp  to event
        match sr WRITE
        jmp  eq write
        match sr READ
        jmp  !eq idle           ; somebody else's
        bit  1 zero
read:   load sr 0xff
        mov  sr fifo nb
        bit  8 shift
        jmp  to event
        set  clear
        bit  1 one chk          ; ne: acknowledged, the controller wants another byte
        jmp  ne read
        jmp  idle
write:  bit  1 zero
        bit  8 one samp
        jmp  to event
        mov  fifo sr
        jmp  write
event:  set  d=1
        jmp  !a start           ; SDA fell: repeated START
        jmp  idle               ; SDA rose: STOP
