; SPI controller, mode 2, 4 MHz, MSB first. SCK uo2, MOSI uo1, CS uo3, MISO ui3.
; Host sends: number of bytes minus one, then the bytes. Every byte is answered with the one received.
.lane 0
.cfg gen lvl1 ret c0
.rate 4000000
.in a=ui3
.pin uo1=d uo2=c uo3=x
frame:  mov  x fifo
        set  x=0
        delay 1
byte:   mov  sr fifo
        bit  8 shift samp
        mov  fifo sr
        jmp  x-- byte
        delay 1
        set  x=1
        delay 1
        jmp  frame
