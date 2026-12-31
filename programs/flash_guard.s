; Write protection for an SPI flash (mode 0): cut into MOSI, turns "write enable" (06) into "write disable" (04) while the
; command passes. Without a write enable the flash refuses every erase and program command. Reads are not touched.
; Controller side ui5, flash side uo1. SCK ui4 and CS ui6 are listened to.
; 07 becomes 05, no other command changes: the choice is made after six bits, which 04 to 07 share.
; shortcut: one line, mode 0. Dual, quad and the volatile write enable (50) are not guarded, add them for a flash that
; accepts them.
.lane 0
.cfg wire ext gate
.in a=ui5 b=ui4 e=ui6
.pin uo1=d
frame:  wait high e
        wait low e
        bit  1 pass             ; the first six bits: 000001?
        jmp  a frame
        bit  1 pass
        jmp  a frame
        bit  1 pass
        jmp  a frame
        bit  1 pass
        jmp  a frame
        bit  1 pass
        jmp  a frame
        bit  1 pass
        jmp  !a frame
        bit  1 zero             ; 06 -> 04
        bit  1 pass
        jmp  frame
