; hstart: the host side of a silencer's start (sil.s, sil81.s; fast2.md path step 3), right after its
; M-E. Needs PORT ($dd00). Interrupts off on return; carry set on a timeout. hsup starts at step 2,
; for a drive program that holds DATA at once (mping.s).
;   1 DATA released: the DOS has let go of the bus (about 0.7 s).
;   2 "up": DATA held in 4 samples 21 or 22 cycles apart. A silenced 1541 pulls DATA for 13 cycles once a
;     quiet period (sil.s), and with up to 3 us of slow rise that covers at most one sample, so a
;     glitch is never taken for up. The drive waits for its jobs first, so this waits about 5.6 s.
;   3 CLK held; DATA released (the drive is silent); CLK released.
hstart: sei
        ldx #0
        ldy #0
hs0:    bit PORT
        bmi hs1                 ; DATA released
        dex
        bne hs0
        dey
        bne hs0
        sec
        rts
hs1:
hsup:   sei
        lda #8
        sta hsn
hs2:    bit PORT                ; up: bit 7 reads 0
        bpl hs4
hs3:    dex
        bne hs2
        dey
        bne hs2
        dec hsn
        bne hs2
        sec
        rts
hs4:    nop                     ; 3 more samples, each 21 or 22 cycles after the last
        nop
        nop
        nop
        nop
        nop
        nop
        bit PORT
        bmi hs3
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        bit PORT
        bmi hs3
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        bit PORT
        bmi hs3
        lda PORT
        and #$07
        ora #$10
        sta PORT                ; CLK held
        ldx #0
        ldy #0
hs5:    bit PORT
        bmi hs6                 ; DATA released: silent
        dex
        bne hs5
        dey
        bne hs5
        sec
        rts
hs6:    lda PORT
        and #$07
        sta PORT                ; CLK released (ATN released, DATA out 0)
        clc
        rts
hsn:    .byte 0
