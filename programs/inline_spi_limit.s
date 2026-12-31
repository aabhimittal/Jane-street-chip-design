; Inline on an SPI bus (mode 0): keeps the 16-bit reading of a sensor within 0x3b14..0xbe40 and repairs its CRC-8.
; Written by tools/limit.py. Wiring and frame are those of inline_spi_sensor.s. Readings count as unsigned.
.equ COMMAND 0xe3

.lane 0                         ; MISO
.cfg wire ext gate
.poly 8 0x31
.in a=ui3 b=ui4 e=flag1
.pin uo1=d
frame:  wait high e
        load crc zeros
        wait low e
both0:  bit  1 pass feed=delta      ; equal to both limits so far
        jmp  a high1
low1:   bit  1 pass feed=delta      ; equal to the low limit so far, below the high one
        jmp  a free2
low2:   bit  1 one feed=delta
        jmp  !a under3
low3:   bit  1 one feed=delta
        jmp  !a under4
low4:   bit  1 one feed=delta
        jmp  !a under5
low5:   bit  1 pass feed=delta
        jmp  a free6
low6:   bit  1 one feed=delta
        jmp  !a under7
low7:   bit  1 one feed=delta
        jmp  !a under8
low8:   bit  1 pass feed=delta
        jmp  a free9
low9:   bit  1 pass feed=delta
        jmp  a free10
low10:  bit  1 pass feed=delta
        jmp  a free11
low11:  bit  1 one feed=delta
        jmp  !a under12
low12:  bit  1 pass feed=delta
        jmp  a free13
low13:  bit  1 one feed=delta
        jmp  !a under14
low14:  bit  1 pass feed=delta
        jmp  a free15
low15:  bit  1 pass feed=delta
        jmp  fix
high1:  bit  1 zero feed=delta      ; equal to the high limit so far, above the low one
        jmp  a over2
high2:  bit  1 pass feed=delta
        jmp  !a free3
high3:  bit  1 pass feed=delta
        jmp  !a free4
high4:  bit  1 pass feed=delta
        jmp  !a free5
high5:  bit  1 pass feed=delta
        jmp  !a free6
high6:  bit  1 pass feed=delta
        jmp  !a free7
high7:  bit  1 zero feed=delta
        jmp  a over8
high8:  bit  1 zero feed=delta
        jmp  a over9
high9:  bit  1 pass feed=delta
        jmp  !a free10
high10: bit  1 zero feed=delta
        jmp  a over11
high11: bit  1 zero feed=delta
        jmp  a over12
high12: bit  1 zero feed=delta
        jmp  a over13
high13: bit  1 zero feed=delta
        jmp  a over14
high14: bit  1 zero feed=delta
        jmp  a over15
high15: bit  1 zero feed=delta
        jmp  fix
free2:  bit  1 pass feed=delta      ; inside: copy the rest
free3:  bit  1 pass feed=delta
free4:  bit  1 pass feed=delta
free5:  bit  1 pass feed=delta
free6:  bit  1 pass feed=delta
free7:  bit  1 pass feed=delta
free8:  bit  1 pass feed=delta
free9:  bit  1 pass feed=delta
free10: bit  1 pass feed=delta
free11: bit  1 pass feed=delta
free12: bit  1 pass feed=delta
free13: bit  1 pass feed=delta
free14: bit  1 pass feed=delta
free15: bit  1 pass feed=delta
        jmp  fix
under3: bit  1 one feed=delta      ; too low: send the low limit
under4: bit  1 one feed=delta
under5: bit  1 zero feed=delta
under6: bit  1 one feed=delta
under7: bit  1 one feed=delta
under8: bit  1 zero feed=delta
under9: bit  1 zero feed=delta
under10: bit  1 zero feed=delta
under11: bit  1 one feed=delta
under12: bit  1 zero feed=delta
under13: bit  1 one feed=delta
under14: bit  1 zero feed=delta
under15: bit  1 zero feed=delta
        jmp  fix
over2:  bit  1 one feed=delta      ; too high: send the high limit
over3:  bit  1 one feed=delta
over4:  bit  1 one feed=delta
over5:  bit  1 one feed=delta
over6:  bit  1 one feed=delta
over7:  bit  1 zero feed=delta
over8:  bit  1 zero feed=delta
over9:  bit  1 one feed=delta
over10: bit  1 zero feed=delta
over11: bit  1 zero feed=delta
over12: bit  1 zero feed=delta
over13: bit  1 zero feed=delta
over14: bit  1 zero feed=delta
over15: bit  1 zero feed=delta
        jmp  fix
fix:    bit  8 xcrc
        bit  1 pass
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
