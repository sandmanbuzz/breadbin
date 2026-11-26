; Lab: step the head N half-tracks in direction DIR (+1 in, $FF out), then set the density
; bits to DEN (already shifted to bits 5-6). About 10 ms per half-step, 40 ms to settle.
DONE = $0003
N    = $0004
DIR  = $0005
DEN  = $0006
TMP  = $0007
VIA2 = $1c00

        .org $0300
        sei
step:   lda N
        beq settle
        dec N
        lda VIA2
        clc
        adc DIR
        and #3
        sta TMP
        lda VIA2
        and #$fc
        ora TMP
        sta VIA2
        ldx #8
        jsr delay
        jmp step
settle: lda VIA2
        and #$9f
        ora DEN
        sta VIA2
        ldx #32
        jsr delay
        lda #1
        sta DONE
        jmp *
delay:  ldy #0
d1:     dey
        bne d1
        dex
        bne delay
        rts
