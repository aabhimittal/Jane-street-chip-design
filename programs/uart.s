; UART, both directions, 8N1. Host bytes go out on uo1; bytes arriving on ui3 go to the host.
.equ BAUD 115200

.lane 0                         ; transmitter
.cfg d0 lsb
.rate BAUD
.pin uo1=d
send:   mov  sr fifo            ; wait for a byte from the host
        bit  1 zero             ; start bit
        bit  8 shift
        bit  1 one              ; stop bit
        jmp  send

.lane 1                         ; receiver
.cfg lsb
.rate BAUD
.in a=ui3
recv:   wait high a
next:   wait fall a align       ; the start edge sets the bit timing
        set  clear
        bit  1 zero chk         ; still low in mid-bit?
        jmp  ne recv            ; no: a glitch
        bit  8 one samp
        bit  1 one chk
        jmp  ne recv            ; no stop bit: drop the byte
        mov  fifo sr
        jmp  next
