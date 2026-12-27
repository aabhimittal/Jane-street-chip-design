; CAN 2.0A node, 500 kbit/s, sample point 75%. RXD ui3. TXD is uio0 and uio1 tied together with a pull-up.
; To send, the host gives lane 0 the number of data bytes, then ID[10:3], then ID[2:0] RTR 0 0 DLC[3:2],
;   then DLC[1:0] in the top two bits, then the data. Answer: 1 sent and acknowledged, 0 no acknowledge,
;   2 arbitration lost or bus error (send it again).
; Received frames come from lane 1: ID[10:3], ID[2:0] RTR IDE 0 DLC[3:2], a byte whose low four bits are
;   the DLC, the data, then 1 for a good checksum (frame was acknowledged) or 0.
; shortcut: no error frames, no error counters and no remote frames, add them for use on a real vehicle bus.
.equ RATE 500000

.lane 0                         ; transmitter
.cfg can d0
.rate RATE 75
.poly 15 0x4599
.in a=ui3
.pin uio0=d:od
next:   mov  x fifo
busy:   wait low a to=11        ; the bus is free after 11 recessive bits
        jmp  to go
        jmp  busy
go:     set  fl=1 clear
        load crc zeros
        bit  1 zero stuff feed=out      ; start of frame
        mov  sr fifo
        bit  8 shift stuff rel chk feed=out
        mov  sr fifo
        bit  8 shift stuff rel chk feed=out
        mov  sr fifo
        bit  2 shift stuff rel chk feed=out
more:   jmp  x-- data
        jmp  check
data:   mov  sr fifo
        bit  8 shift stuff rel chk feed=out
        jmp  more
check:  bit  15 crc stuff rel chk
        jmp  ne lost
        bit  1 one              ; delimiter, after a last stuff bit if one is due
        bit  1 one chk          ; ne: somebody acknowledged
        jmp  ne good
        load fifo 0
        jmp  end
good:   load fifo 1
end:    bit  8 one              ; end of frame
        set  fl=0
        jmp  next
lost:   set  fl=0
        load fifo 2
        jmp  next

.lane 1                         ; receiver, acknowledges good frames that are not our own
.cfg can d0 resync fallsync
.rate RATE 75
.poly 15 0x4599
.in a=ui3 e=flag1
.pin uio1=d:oe
idle:   wait low a to=9         ; longer than any run inside a frame
        jmp  to ready
        jmp  idle
ready:  wait fall a align
        set  clear
        load crc zeros
        bit  1 one stuff feed=in
        bit  8 one samp stuff feed=in
        mov  fifo sr
        bit  8 one samp stuff feed=in
        mov  fifo sr
        bit  2 one samp stuff feed=in   ; completes the DLC in the low bits
        mov  fifo sr
        load x 15
        and  x sr
        match x >= 8
        jmp  !eq more
        load x 8
more:   jmp  x-- data
        jmp  check
data:   bit  8 one samp stuff feed=in
        mov  fifo sr
        jmp  more
check:  bit  15 crc stuff chk
        bit  1 one chk
        jmp  ne bad
        jmp  e done             ; our own frame
        set  oe=1
        bit  1 zero             ; acknowledge
        bit  1 one
        set  oe=0
done:   load fifo 1
        jmp  idle
bad:    load fifo 0
        jmp  idle
