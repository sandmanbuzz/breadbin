; mute81: keep a 1581 off the bus for a while (margin.py, the passive drive during the probe). After the
; idea in Krill's Loader v194 (install.s, drvslnc81; "Loader by Krill", BSD-style; studied, not copied):
; on the 1581 ATNA is an enable (CIA port B bit 4), not an XOR with ATN as on the 1541, so with it
; clear and interrupts off the drive never pulls DATA, whatever ATN does. After about COUNT x 0.16 s (40: 6.5 s)
; (2 MHz), plus (COUNT2 - 1) x 41 s with -D COUNT2 (hw4.py), it resets itself through the vector, back into its DOS with a clean state.
; Uploaded by M-W to $0300, started by M-E.
.ifndef COUNT
COUNT = 40
.endif
        .org $0300
        sei
        lda #$00
        sta $4001               ; CIA port B: DATA, CLK released, ATNA (the auto-ack enable) off
        ldx #0
        ldy #0
        lda #COUNT
l:      dex
        bne l
        dey
        bne l
        sec
        sbc #1
        bne l
.ifdef COUNT2
        dec c2                  ; then COUNT2 - 1 more rounds of 256 (about 41 s each)
        bne l
.endif
        jmp ($fffc)
.ifdef COUNT2
c2:     .byte COUNT2
.endif
