; I2C controller, 400 kHz, open drain with clock stretching. SDA uio0, SCL uio1.
; Host sends: address<<1 | read, number of bytes minus one, then (writes only) the bytes.
; To the host: 1 if the address was acknowledged (0: not, and nothing more), then the bytes read.
.lane 0
.cfg gen stretch ret c0 d0 hold
.rate 400000 54                 ; clock low for 1.35 us; the standard asks for 1.3
.in a=uio0 b=uio1
.pin uio0=d:od uio1=c:od
idle:   mov  x fifo             ; address
        mov  y fifo             ; count - 1
        set  d=0                ; START
        delay 1
        mov  sr x
        bit  8 shift
        set  clear
        bit  1 one chk          ; ne: someone pulled SDA low, an acknowledge
        jmp  !ne nobody
        load fifo 1
        mov  sr x
        load x 1
        and  sr x
        match sr 1
        jmp  eq read
write:  mov  sr fifo
        bit  8 shift
        bit  1 one
        jmp  y-- write
stop:   delay 1                 ; STOP
        set  d=0
        delay 1
        set  c=1
        delay 1
        set  d=1
        delay 1
        jmp  idle
read:   bit  8 one samp
        mov  fifo sr
        match y 0
        jmp  eq last
        bit  1 zero             ; acknowledge: more please
        jmp  y-- read
last:   bit  1 one
        jmp  stop
nobody: load fifo 0
        mov  sr x
        load x 1
        and  sr x
        match sr 1
        jmp  eq stop
drop:   mov  sr fifo            ; the bytes of a refused write
        jmp  y-- drop
        jmp  stop
