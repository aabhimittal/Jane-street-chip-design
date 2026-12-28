; Inline on I2C: replaces the 16-bit reading of the sensor at address READ>>1 and repairs its CRC-8.
; SDA is cut: controller side uio0, sensor side uio2. SCL (uio1) is shared and only listened to.
; Sensor answer: high byte, low byte, CRC-8 (SHT3x and many others).
.equ READ 0x89                  ; address 0x44, read
.equ HIGH 0x12
.equ LOW  0x34
.equ RISE 20                    ; clocks to wait for a released half of SDA to read high: its rise time plus 3.
                                ; 20 suits 400 kHz and 280 ns; use 64 at 100 kHz and 1 us

.lane 0                         ; sensor to controller, edited on the way through
.cfg wire ext gate opendrain
.half RISE 2
.poly 8 0x31
.in a=uio2 b=uio1 e=flag1       ; flag high: not our transfer
.pin uio0=d:od
frame:  wait high e
        wait low e
        load crc zeros
        bit  1 pass             ; the sensor acknowledges its address
        load sr HIGH
        bit  8 shift feed=delta
        bit  1 pass             ; the controller's acknowledge: not ours to touch
        load sr LOW
        bit  8 shift feed=delta
        bit  1 pass
        bit  8 xcrc
        bit  1 pass
        jmp  frame

.lane 1                         ; controller to sensor, unchanged; finds the address
.cfg wire ext startstop opendrain
.half RISE 2
.in a=uio0 b=uio1
.pin uio2=d:od
idle:   set  fl=1
        wait fall a
        jmp  !b idle            ; START is SDA falling while SCL is high
start:  bit  8 pass samp
        jmp  to event
        match sr READ
        jmp  !eq idle
        set  fl=0
rest:   bit  32 pass
        jmp  to event
        jmp  rest
event:  set  fl=1
        jmp  !a start           ; repeated START
        jmp  idle
