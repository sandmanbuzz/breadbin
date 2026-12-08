; hookdrv.s: the VICE tests' driver (hookins.s with TEST; test_gcr_write.Hook*). After the install it waits for
; dgo; then one LOAD as DTB 1.1 calls it ($01 as BASIC's RUN left it, $37; SETLFS 1, ddev, dsa; SETNAM
; dnm; A dver, X/Y dxy; JSR $FFD5), dfil first filling $2000-$CFFF with each page's number (DTB's fill).
; It records what the LOAD returned and the cycles it took (CIA 2's timers, one 32-bit down counter), then
; whether the jiffy clock ($A2) moves within about 0.6 s of the return (IRQs on, timer A running).
drv:    lda #1
        sta drdy
ddw:    lda dgo
        beq ddw
        lda #0
        sta dgo
        sta drdy
        lda dfil
        beq dd1
        lda #$20
        sta zp + 1
        ldy #0
        sty zp
df1:    lda zp + 1
df2:    sta (zp),y
        iny
        bne df2
        inc zp + 1
        lda zp + 1
        cmp #$d0
        bne df1
dd1:    lda dnl
        ldx #<dnm
        ldy #>dnm
        jsr SETNAM
        lda #1
        ldx ddev
        ldy dsa
        jsr SETLFS
        lda #$7f
        sta $dd0d
        lda #$ff
        sta $dd04
        sta $dd05
        sta $dd06
        sta $dd07
        lda #$51
        sta $dd0f
        lda #$11
        sta $dd0e
        lda $dc0f               ; the TOD clock from zero, its mains bit set as DTB sets it at 50 Hz: a hook
        and #$7f                ; that clears the bit makes the benchmark's clock run slow (test_dtb)
        sta $dc0f
        lda $dc0e
        ora #$80
        sta $dc0e
        lda #0
        sta $dc0b               ; hours stop it, tenths start it
        sta $dc0a
        sta $dc09
        sta $dc08
        lda dscr                ; the screen and the sprites as the test wants them
        sta $d011
        lda dspr
        sta $d015
        lda dver
        ldx dxy
        ldy dxy + 1
        jsr LOAD
        php
        sta da
        lda $d011               ; what the LOAD left (bit 7 is the raster's)
        and #$7f
        sta dvic
        lda $d015
        sta dvic + 1
        lda #0
        sta $d015
        lda #0
        sta $dd0e               ; A first: no underflow into B between the two
        sta $dd0f
        lda $dc0b               ; latches until the tenths are read
        lda $dc0a
        sta dtod
        lda $dc09
        sta dtod + 1
        lda $dc08
        sta dtod + 2
        stx dx
        sty dy
        pla
        sta dp
        ldx #3
dd2:    lda $dd04,x
        sta dtm,x
        dex
        bpl dd2
        lda $90
        sta dst
        lda $ae
        sta dae
        lda $af
        sta dae + 1
        lda $b9
        sta db9
        lda $01
        sta d01
        lda #0
        sta dj
        lda $a2
        ldx #0
        ldy #0
dd3:    cmp $a2
        bne dd4
        dex
        bne dd3
        dey
        bne dd3
        beq dd5
dd4:    inc dj
dd5:    lda #0                  ; after a load from device 8: device dedv's error channel (8: as DTB reads it)
        sta derr
        sta derr + 1
        lda dp
        lsr
        bcs dd7
        lda ddev
        cmp #8
        bne dd7
        lda #15
        tay
        ldx dedv
        jsr SETLFS
        lda #0
        jsr SETNAM
        jsr OPEN
        ldx #15
        jsr CHKIN
        jsr CHRIN
        sta derr
        jsr CHRIN
        sta derr + 1
dd6:    jsr CHRIN               ; to the end of the message
        cmp #13
        bne dd6
        jsr CLRCHN
        lda #15
        jsr $ffc3               ; CLOSE
dd7:    inc ddone
        jmp drv
drdy:   .byte 0
dgo:    .byte 0
ddone:  .byte 0
dfil:   .byte 1
ddev:   .byte 8
dsa:    .byte 0
dver:   .byte 0
dxy:    .word $2000
dnl:    .byte 1
dnm:    .byte "X", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
da:     .byte 0
dx:     .byte 0
dy:     .byte 0
dp:     .byte 0
dtm:    .res 4
dst:    .byte 0
dae:    .word 0
db9:    .byte 0
d01:    .byte 0
dj:     .byte 0
derr:   .byte 0, 0
dedv:   .byte 8                 ; the device whose error channel is read
dtod:   .byte 0, 0, 0           ; TOD after the LOAD: minutes, seconds, tenths (BCD)
dscr:   .byte $1b               ; $d011 for the LOAD
dspr:   .byte 0                 ; $d015 for the LOAD
dvic:   .byte 0, 0              ; $d011, $d015 after it
dend:
