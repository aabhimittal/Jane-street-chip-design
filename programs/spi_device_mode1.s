; SPI device, mode 1, MSB first. SCK ui4, MOSI ui3, CS ui5, MISO uio0 (released while CS is high).
; Bytes from the controller go to the host; replies come from the host, zero when none are waiting.
.lane 0
.cfg ext gate lvl1
.in a=ui3 b=ui4 e=ui5
.pin uio0=d:oe
idle:   set  oe=0
        wait low e
        set  oe=1
        match y 1               ; y: a reply that was not sent yet is waiting in x
        jmp  eq send
next:   load x 0
        mov  x fifo nb
        jmp  to send
        load y 1
send:   mov  sr x
        bit  8 shift samp
        jmp  to idle            ; CS rose
        mov  fifo sr
        load y 0
        jmp  next
