; mprobe: the C64 side of the ATN-link margin probe (margin.py, fast2.md). A PRG with a SYS line, for the
; stock-shaped KERNAL the machine boots (JiffyDOS on the Ultimate is fine). Steps, res says which failed:
;   1 the machine: CIA1 timer A over one frame (cycles a frame) and the highest raster line
;   2 OPEN 15,dev,15; M-W mping.bin to $0500 and pat.bin to $0600 (32 bytes a command)
;   3 M-E $0500, the start handshake (DATA held, we hold CLK, DATA released, we release CLK)
;   4 screen off (no bad lines: a stolen cycle only lengthens G), 16384 flips: each flip is a write to
;     DDRA, the sample a read of $DD00 G = P + 4 cycles after it; flip to flip 27 + P + Q cycles
;   5 the error channel, CLOSE 15. Then res 0, done 1, jmp *.
; Built with -D P=.. -D Q=.. -D DEV=.. (P, Q >= 2) and --bin-include-dir holding mping.bin, pat.bin.
SETLFS = $ffba
SETNAM = $ffbd
OPEN   = $ffc0
CLOSE  = $ffc3
CHKIN  = $ffc6
CHKOUT = $ffc9
CLRCHN = $ffcc
CHRIN  = $ffcf
CHROUT = $ffd2
STATUS = $90
PORT   = $dd00
DDRA   = $dd02
REL    = $3f
ASR    = $37
BUF    = $2000                 ; 64 pages of samples
ptr    = $fb
src    = $fd

.macro pad n
.if (n) < 2
.error "pad: 2 cycles at least"
.endif
.if (n) .mod 2
        bit $ea
.repeat ((n) - 3) / 2
        nop
.endrepeat
.else
.repeat (n) / 2
        nop
.endrepeat
.endif
.endmacro

        .org $07ff
        .word $0801
        .word bend, 10
        .byte $9e, "2061", 0
bend:   .word 0
        .assert * = 2061, error, "SYS address"
start:  lda #1
        sta res
        jsr clock
        ldx #120                ; let a drive the reset woke up finish its start (about 2 s)
w0:     jsr frame
        dex
        bne w0
.ifdef SDEV
        lda #6
        sta res                 ; 6: muting the passive 1581 (mute81.s)
        lda #14
        ldx #SDEV
        ldy #15
        jsr SETLFS
        lda #0
        jsr SETNAM
        jsr OPEN
        bcc :+
        jmp fail
:       ldy #0
        lda #mmwe - mmw
        jsr send14
        bcc :+
        jmp fail
:       ldy #mme - mmw
        lda #mmee - mme
        jsr send14
        bcc :+
        jmp fail
:       lda #1
        sta res
.endif
        inc res                 ; 2
        lda #15
        ldx #DEV
        ldy #15
        jsr SETLFS
        lda #0
        jsr SETNAM
        jsr OPEN
        bcc :+
        jmp fail
:       lda #<code
        ldx #>code
        ldy #$05
        jsr mwall
        bcc :+
        jmp fail
:       lda #<pat
        ldx #>pat
        ldy #$06
        jsr mwall
        bcc :+
        jmp fail
:       inc res                 ; 3
        ldx #15
        jsr CHKOUT
        bcc :+
        jmp fail
:       lda #'M'
        jsr CHROUT
        lda #'-'
        jsr CHROUT
        lda #'E'
        jsr CHROUT
        lda #$00
        jsr CHROUT
        lda #$05
        jsr CHROUT
        jsr CLRCHN
        sei
        ldx #0
        ldy #0
h1:     bit PORT                ; DATA held: bit 7 reads 0
        bpl h2
        dex
        bne h1
        dey
        bne h1
        jmp fail
h2:     lda PORT
        and #$07
        ora #$10
        sta PORT                ; CLK held
        ldx #0
        ldy #0
h3:     bit PORT
        bmi h4                  ; DATA released
        dex
        bne h3
        dey
        bne h3
        jmp fail
h4:     lda PORT
        and #$07
        sta PORT                ; CLK released, ATN released (PRA bit 3 0), DATA out 0
        inc res                 ; 4
        lda $d011
        and #$ef
        sta $d011               ; DEN off: no bad lines from the next frame on
v1:     lda $d011
        bpl v1
v2:     lda $d011
        bmi v2
        lda #<BUF
        sta ptr
        lda #>BUF
        sta ptr + 1
        lda #64
        sta pages
        ldy #0
        ldx #ASR
fl:     stx DDRA                ; the flip
        pad P
        lda PORT                ; the sample, G = P + 4 after the flip
        sta (ptr),y
        txa
        eor #REL ^ ASR
        tax
        iny
        beq pg
        pad Q
        jmp fl
pg:     inc ptr + 1
        dec pages
        bne fl
        lda #REL
        sta DDRA
        lda $d011
        ora #$10
        sta $d011
        ldx #0
x3:     dex                     ; the drive returns to its DOS
        bne x3
        cli
        inc res                 ; 5
        ldx #15
        jsr CHKIN
        bcc :+
        jmp fail
:       ldy #0
er:     jsr CHRIN
        sta err,y
        iny
        cmp #$0d
        beq er1
        cpy #40
        bne er
er1:    jsr CLRCHN
        lda #15
        jsr CLOSE
        lda #0
        sta res
fail:   sei
        inc done
        jmp *

.ifdef SDEV
; A bytes from mmw + Y to channel 14 as one command; carry set on a failure
send14: sta cnt
        sty off
        ldx #14
        jsr CHKOUT
        bcs s9
        ldy off
s1:     lda mmw,y
        jsr CHROUT
        iny
        dec cnt
        bne s1
        jsr CLRCHN
        lda STATUS
        cmp #1
s9:     rts
cnt:    .byte 0
mmw:    .byte "M-W", $00, $03, mme - mmw - 6
        .incbin "mute81.bin"
mme:    .byte "M-E", $00, $03
mmee:
mmwe    = mme
.endif

; M-W the 256 bytes at A/X to drive page Y, 32 a command; carry set on a failure
mwall:  sta src
        stx src + 1
        sty dhi
        lda #0
        sta off
mw:     ldx #15
        jsr CHKOUT
        bcs mw9
        lda #'M'
        jsr CHROUT
        lda #'-'
        jsr CHROUT
        lda #'W'
        jsr CHROUT
        lda off
        jsr CHROUT
        lda dhi
        jsr CHROUT
        lda #32
        jsr CHROUT
        ldy off
        ldx #32
mw2:    lda (src),y
        jsr CHROUT
        iny
        dex
        bne mw2
        sty off
        jsr CLRCHN
        lda STATUS
        bne mw8
        lda off
        bne mw
        clc
        rts
mw8:    sec
mw9:    rts

; cycles a frame (CIA1 timer A from $FFFF, started and stopped at raster line 0) and the top line
clock:  sei
        lda #$7f
        sta $dc0d
        lda #$00
        sta $dc0e
        lda #$ff
        sta $dc04
        sta $dc05
        lda #0
        sta maxl
        sta maxl + 1
        jsr frame
        lda #$11
        sta $dc0e               ; load and start
c0:     lda $d012
        beq c0                  ; off line 0 first
c1:     lda $d011               ; follow the frame, keep the highest line
        bpl c2
        lda $d012
        cmp maxl
        bcc c2
        sta maxl
        lda #1
        sta maxl + 1
c2:     lda $d012
        bne c1
        lda $d011               ; after the low byte: line 256 still reads bit 7 set
        bmi c1                  ; until line 0 again
        lda #$00
        sta $dc0e
        lda $dc04
        sta tim
        lda $dc05
        sta tim + 1
        lda #$81
        sta $dc0d               ; the KERNAL's interrupt again (its timer is set up again below)
        lda #$11
        sta $dc0e
        cli
        rts

; wait for the next line 0
frame:  lda $d012
        beq frame
f1:     lda $d011
        bmi f1
        lda $d012
        bne f1
        rts

res:    .byte 0
done:   .byte 0
pages:  .byte 0
off:    .byte 0
dhi:    .byte 0
tim:    .word 0
maxl:   .word 0
err:    .res 41
        .res <-*, 0
code:   .incbin "mping.bin"
        .res code + 256 - *, 0
pat:    .incbin "pat.bin"
