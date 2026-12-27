; SWD host, 2 MHz: SWCLK uo1, SWDIO uio0 (pull-up).
; Host sends 0 and a byte to clock out as it is (line reset, protocol switch, idle), or
;   a read request byte:  answered with ACK, then for ACK=1 four data bytes (low first) and parity (0 good)
;   a write request byte: answered with ACK; send four data bytes after ACK=1
; ACK arrives in the top three bits of its byte: 0x20 is OK, 0x40 WAIT, 0x80 FAULT.
.lane 0
.cfg gen ret lsb oe0 d0
.rate 2000000
.poly 1 1                       ; a one-bit checksum is the parity
.in a=uio0
.pin uo1=c uio0=d:oe
next:   mov  sr fifo
        match sr 0
        jmp  !eq req
        mov  sr fifo
        bit  8 shift
        jmp  next

req:    mov  y sr
        bit  8 shift
        set  oe=0 d=1 clear
        load crc zeros
        load x 3
        bit  1 one              ; turnaround
        load sr 0
        bit  3 one samp         ; ACK
        mov  fifo sr
        match sr 0x20
        jmp  !eq turn
        load sr 4               ; request bit 2: 1 is a read
        and  sr y
        match sr 0
        jmp  eq write
read:   bit  8 one samp feed=in
        mov  fifo sr
        jmp  x-- read
        load sr 0
        bit  1 crc chk
        jmp  ne bad
        load fifo 0
        jmp  turn
bad:    load fifo 1
turn:   bit  1 one              ; turnaround: the target lets go
        set  oe=1
        jmp  next

write:  bit  1 one              ; turnaround
        set  oe=1
wbyte:  mov  sr fifo
        bit  8 shift feed=out
        jmp  x-- wbyte
        bit  1 crc
        jmp  next
