; WS2812 LED strip on uo1, 800 kbit/s. Give the bytes in order green, red, blue; stop for 300 us to show them.
; Every data bit is three cells: high, the bit itself, low.

.lane 0
.half 12 13                     ; a cell is 25 clocks, 0.42 us
.pin uo1=d
send:   mov  sr fifo
        load x 7
next:   bit  1 one
        bit  1 shift
        bit  1 zero
        jmp  x-- next
        jmp  send
