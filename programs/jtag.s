; JTAG adapter: TCK uio0, TDI uo1, TMS uo2, TDO ui3. Two lanes shift side by side, 8 clocks per byte.
; Host, for every 8 clocks: a TMS byte to lane 1, then a TDI byte to lane 0; read a TDO byte from lane 0.
; Bytes go least significant bit first.
.lane 0                         ; TCK, TDI, TDO
.cfg gen ret lsb
.rate 4000000
.in a=ui3
.pin uo1=d uio0=c
byte:   mov  sr fifo
        bit  8 shift samp
        mov  fifo sr
        jmp  byte

.lane 1                         ; TMS, clocked by TCK itself
.cfg ext lsb d0
.in b=uio0
.pin uo2=d
byte:   mov  sr fifo
        bit  8 shift
        jmp  byte
