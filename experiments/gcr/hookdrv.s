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
        lda dmode               ; RES lab: 1 the KERNAL's LISTEN/TALK by hand, 2 a SAVE; 3 srv5's session
        bne dm0                 ; handshake, 5 the hook's probe (each then left: a host lost there), 20 ms,
        jmp dd0                 ; then 1
dm0:    cmp #2
        bne dsv2
        jmp dsvx
dsv2:   cmp #7                  ; 7: OPEN 15,ddev,15,dnm (a DOS command), CLOSE 15, then the error channel
        bne dsv7
        lda dnl
        ldx #<dnm
        ldy #>dnm
        jsr SETNAM
        lda #15
        tay
        ldx ddev
        jsr SETLFS
        jsr OPEN
        lda #15
        jsr $ffc3
        jmp dd5
dsv7:
        cmp #1
        beq drx0
        sei
        ldx $01
        stx dsv1
        ldx #$35                ; the hook's code under the KERNAL
        stx $01
        cmp #3
        bne dm5
        jsr pss
        jmp dm6
dm5:    ldy #2
        jsr hprb
        lda dmode
        cmp #6
        bne dm6
        lda $dd00               ; 6: the probe, then ATN held (bit 3) until drel: srv5 deaf must still hand
        ora #$08                ; the drive back within its cap; dhc: 11-cycle polls from 1.3 ms after the
        sta $dd00               ; ATN edge to the drive's ATN acknowledge (DATA held: handed back), 0 none
        ldx #0
dm9:    dex
        bne dm9
        ldy #0
dm10:   bit $dd00
        bpl dm11
        inx
        bne dm10
        iny
        bne dm10
dm11:   stx dhc
        sty dhc + 1
dm8:    lda drel
        beq dm8
        lda $dd00
        and #$f7
        sta $dd00
dm6:    lda dsv1
        sta $01
        cli
        ldy #16                 ; about 20 ms
        ldx #0
dm7:    dex
        bne dm7
        dey
        bne dm7
drx0:   lda dedv                ; LISTEN dedv, SECOND 15, UNLSN (a wedge's '@'), then TALK dedv, TKSA 15,
        jsr $ffb1               ; ACPTR to the CR, UNTLK: the error channel by the vectors' callees
        lda #$6f
        jsr $ff93
        jsr $ffae
        lda $90
        sta dst
        lda dedv
        jsr $ffb4
        lda #$6f
        jsr $ff96
        ldy #0
drx1:    jsr $ffa5
        sta dbuf,y
        iny
        cmp #13
        beq drx2
        cpy #40
        bne drx1
drx2:    sty dbl
        jsr $ffab
        lda $90
        sta dst + 1
        jmp dd7
dsvx:    lda dnl                 ; SAVE dnm from dxy to dsnd (SETLFS 1, ddev, dsa), then the error channel
        ldx #<dnm
        ldy #>dnm
        jsr SETNAM
        lda #1
        ldx ddev
        ldy dsa
        jsr SETLFS
        lda dxy
        sta zp
        lda dxy + 1
        sta zp + 1
        lda dsp01                 ; dsp01: $01 for the SAVE (0 as RUN left it, $37)
        beq dsv3
        sta $01
dsv3:   lda dscr                ; the screen and the sprites as the test wants them
        sta $d011
        lda dspr
        sta $d015
        lda #zp
        ldx dsnd
        ldy dsnd + 1
        jsr $ffd8
        sta da
        php
        pla
        sta dsp                 ; the SAVE's P
        ldx $d011               ; what it left (the raster's bit 7 off in sv)
        stx dvic
        ldx $d015
        stx dvic + 1
        ldx #0
        stx $d015
        and #$fe                ; dd5 reads the error channel when C is clear in dp
        sta dp
        lda #$37
        sta $01
        lda $90
        sta dst
        jmp dd5
dd0:    lda dfil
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
        lda dedv                ; 0: no error channel read
        beq dd7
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
dsp01:  .byte 0
dmode:  .byte 0                 ; RES lab (above)
drel:   .byte 0                 ; RES lab: mode 6 releases ATN when not 0
dhc:   .word 0                 ; RES lab: mode 6's count (above)
dsnd:   .word 0                 ; the SAVE's end (exclusive)
dbl:    .byte 0
dsp:    .byte 0
dbuf:   .res 40
dsv1:   .byte 0
dend:
