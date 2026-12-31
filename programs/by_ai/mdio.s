; Written by Nemotron 3 Ultra from docs/isa.md and two examples alone, try 3. Not edited.
; MDIO (IEEE 802.3 Clause 22) Write Frames
; MDC (clock) on uo2, idle low; MDIO (data) on uo1, idle high.
; 2 MHz MDC @ 60 MHz chip clock -> half period 15 cycles (250 ns)
; Host provides 4 bytes per frame via FIFO: PHYAD, REGAD, DATA_H, DATA_L
; PHYAD/REGAD use 5 LSBs of each byte (bits 4..0), sent MSB first.
; DATA uses 16 bits (2 bytes) MSB first.

.lane 0
.cfg gen ret              ; Generate clock on c (uo2), return to low (idle low)
.half 15 15               ; 15 cycles low, 15 cycles high = 2 MHz
.pin uo2=c uo1=d          ; MDC on uo2, MDIO on uo1

    set d=1               ; Idle MDIO high (d register used by zero/one actions)

frame:
    mov x fifo            ; Wait for PHYAD byte (host sends 4 bytes/frame)
    bit 32 one            ; 32-bit preamble (1)
    bit 1 zero            ; Start 0
    bit 1 one             ; Start 1
    bit 1 zero            ; Opcode Write 0
    bit 1 one             ; Opcode Write 1

    ; PHY Address (5 bits from byte 0 bits 4..0)
    add x x               ; Shift left 3 (x8) to align bit 4 to bit 7
    add x x
    add x x
    mov sr x              ; Move to shift register (top bits)
    bit 5 shift           ; Send 5 bits MSB first

    ; Register Address (5 bits from byte 1 bits 4..0)
    mov x fifo            ; Wait for REGAD byte
    add x x
    add x x
    add x x
    mov sr x
    bit 5 shift           ; Send 5 bits MSB first

    bit 1 one             ; Turnaround 1
    bit 1 zero            ; Turnaround 0

    ; Data (16 bits from byte 2, 3)
    mov sr fifo           ; Wait for DATA high byte
    bit 8 shift
    mov sr fifo           ; Wait for DATA low byte
    bit 8 shift

    bit 1 one             ; Drive idle high for one cell (inter-frame gap)
    jmp frame             ; Next frame
