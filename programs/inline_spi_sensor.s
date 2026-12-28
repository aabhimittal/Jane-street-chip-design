; Inline on an SPI bus (mode 0): replaces the 16-bit reading a sensor returns and repairs its CRC-8.
; Only MISO is cut: sensor side ui3, controller side uo1. SCK ui4, MOSI ui5 and CS ui6 are listened to.
; Frame: the controller sends COMMAND, the sensor answers high byte, low byte, CRC-8.
.equ COMMAND 0xe3
.equ HIGH 0x12
.equ LOW  0x34

.lane 0                         ; MISO, edited on the way through
.cfg wire ext gate
.poly 8 0x31
.in a=ui3 b=ui4 e=flag1         ; flag high: not our frame. Also ends an edit when CS rises early
.pin uo1=d
frame:  wait high e
        load crc zeros          ; everything ready before the command is known
        load sr HIGH
        wait low e
        bit  8 shift feed=delta
        load sr LOW
        bit  8 shift feed=delta
        bit  8 xcrc
        bit  1 pass             ; an edit lasts until the next bit begins
        jmp  frame

.lane 1                         ; watches MOSI and CS for the command
.cfg ext gate
.in a=ui5 b=ui4 e=ui6
idle:   set  fl=1
        wait high e
        wait low e
        bit  8 one samp
        match sr COMMAND
        jmp  !eq idle
        set  fl=0
        wait high e
        jmp  idle
