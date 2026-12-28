; 1-Wire bus master on uio0 (open drain, external pull-up), standard speed.
; Host gives 0: reset the bus; the answer is 0x00 if a device is present and 0x80 if not.
; Host gives n, then n bytes: each is sent and the byte seen on the bus comes back. Send 0xff to read.

.lane 0
.cfg lsb d0
.rate 125000                    ; a cell is 8 us, a slot nine cells
.in a=uio0
.pin uio0=d:od
idle:   mov  x fifo
        jmp  x-- byte
        load sr 0               ; reset: 512 us low
        bit  32 zero
        bit  32 zero
        bit  8 one
        bit  1 one samp         ; 68 us after release
        bit  32 one
        bit  24 one
        mov  fifo sr
        jmp  idle
byte:   mov  sr fifo
        load y 7
slot:   bit  1 zero             ; the master starts every slot
        bit  1 shift samp       ; writes the bit, or releases the line and reads after 12 us
        delay 6                 ; the output stays as it is
        bit  1 one              ; recovery
        jmp  y-- slot
        mov  fifo sr
        jmp  x-- byte
        jmp  idle
