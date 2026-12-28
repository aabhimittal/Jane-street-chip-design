; Low-speed USB (1.5 Mbit/s): answers IN tokens for one address and endpoint, as an interrupt endpoint does.
; D- is uio0 (with the 1.5 kohm pull-up that marks a low-speed device), D+ is uio1.
; Host gives a report as: PID byte (0xc3 DATA0 or 0x4b DATA1), number of bytes minus one, the bytes.
; Without a report the lane answers NAK. After sending one it tells the host 1 (acknowledged: use the
; other PID next time) or 0 (not: give the same report again).
; shortcut: no SETUP or OUT transfers, so enumeration needs a further lane or the host's help.
.equ TOKEN_LO 0x85              ; address bits 6..0, lowest endpoint bit on top: address 5, endpoint 1
.equ TOKEN_HI 0x60              ; endpoint bits 3..1, then the token's CRC-5

.lane 0
.cfg usb nrzi lsb diff resync d0 crcinv
.rate 1500000
.poly 16 0x8005
.in a=uio0 e=uio1
.pin uio0=d:oe uio1=c:oe
idle:   wait low a to=8         ; idle: D- high for longer than any run of ones in a packet
        jmp  to ready
        jmp  idle
ready:  set  clear
        wait fall a align
        bit  8 one samp stuff
        match sr 0x80           ; SYNC
        jmp  !eq idle
        bit  8 one samp stuff
        match sr 0x69           ; IN
        jmp  !eq idle
        bit  8 one samp stuff
        match sr TOKEN_LO
        jmp  !eq idle
        bit  8 one samp stuff
        match sr TOKEN_HI
        jmp  !eq idle
        wait low a              ; end of packet: both lines low, then D- high
        wait low e
        wait high a
        delay 2                 ; a device answers after 2 to 6.5 bit times
        set  oe=1 d=1 c=0 clear
        load sr 0x80
        bit  8 shift stuff
        load x 0
        mov  x fifo nb          ; PID of a waiting report
        jmp  to nak
        mov  y fifo
        mov  sr x
        bit  8 shift stuff
        load crc ones
data:   mov  sr fifo
        bit  8 shift stuff feed=out
        jmp  y-- data
        bit  16 crc stuff
        call eop
        wait fall a align to=18 ; the host's handshake
        jmp  to lost
        bit  8 one samp stuff
        bit  8 one samp stuff
        match sr 0xd2           ; ACK
        jmp  !eq lost
        load fifo 1
        jmp  idle
lost:   load fifo 0
        jmp  idle
nak:    load sr 0x5a
        bit  8 shift stuff
        call eop
        jmp  idle

eop:    delay 0                 ; both lines low for two bit times, then idle for one
        set  d=0 c=0
        delay 2
        set  d=1
        delay 1
        set  oe=0 clear
        ret
