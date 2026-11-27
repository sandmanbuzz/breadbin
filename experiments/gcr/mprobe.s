; mprobe: the C64 side of the ATN-link margin probe (margin.py, fast2.md). A PRG with a SYS line, for the
; stock-shaped KERNAL the machine boots (JiffyDOS on the Ultimate is fine). Steps, res says which failed:
;   1 the machine: CIA1 timer A over one frame (cycles a frame) and the highest raster line
;   2 OPEN 15,dev,15; M-W mping.bin to $0500 and pat.bin to $0600 (32 bytes a command); before step 6,
;     which silences: ordinary IEC while a sil.s is silenced is corrupted by its DATA glitch. -D LATE
;     puts it after step 6 instead (the old order, a control that bends the upload)
;   3 M-E $0500, the start handshake (DATA held, we hold CLK, DATA released, we release CLK)
;   4 screen off (no bad lines: a stolen cycle only lengthens G), 16384 flips: each flip is a write to
;     DDRA, the sample a read of $DD00 G = P + 4 cycles after it; flip to flip 27 + P + Q cycles
;   5 the error channel; 10 M-R $0500-$06FF back into RB ($6000; margin.py compares it), CLOSE 15.
;     Then res 0, done 1, jmp *. A failure: done 1 with res the step; with SIL the exit signal first.
; Built with -D P=.. -D Q=.. -D DEV=.. (P, Q >= 2) and --bin-include-dir holding mping.bin, pat.bin.
; -D SDEV=n: device n, a 1581, is kept quiet by mute81.bin (it resets itself afterwards), step 6.
; -D SIL as well: by sil81.bin instead, which must give it back intact (fast2.md path step 3).
; -D SDEV2=n as well: device n, a 1541, silenced by sil.bin after SDEV (the order is the rule: sil.s
; pulls DATA once a quiet period, which ordinary IEC reads as a level), OPEN 13,n,15 and OPEN 5,n,5,"#"
; (res 8); at the end its error channel into err3, CLOSE 5, CLOSE 13 (res 9). Steps:
;   6 OPEN 14,SDEV,15; OPEN 3,SDEV,3,"#" and its buffer number; OPEN 4,SDEV,4,"#" and its buffer
;     number into bufm, B-P 4 0 and the 8-byte marker written to it; M-W sil81 into channel 3's
;     buffer, M-E, the start handshake (hstart). After step 4: the exit signal (CLK and DATA held,
;     ATN released, 4 frames).
;   7 one more byte from channel 3 into hash; B-P 4 0 and 8 bytes from channel 4 into mk2, the
;     STATUS of those reads ORed into mks (the open channels and their buffers survived); SDEV's
;     error channel into err2; CLOSE 4, CLOSE 3, CLOSE 14.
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
RB     = $6000                 ; the drive's $0500-$06FF read back (step 10)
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

.macro upload
        lda #2
        sta res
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
:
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
.ifndef LATE
        upload                  ; before any silencer: no ordinary IEC while a sil.s is silenced
.endif
.ifdef SIL
        lda #6
        sta res
        lda #SDEV
        ldx #14
        ldy #3
        jsr silset
        lda #<silb
        ldx #>silb
        ldy #SILN
        jsr silup
        bcc :+
        jmp fail
:       lda sbuf
        sta bufn
  .ifdef SDEV2
        lda #8
        sta res
        lda #SDEV2
        ldx #13
        ldy #5
        jsr silset
        lda #<sil2b
        ldx #>sil2b
        ldy #SIL2N
        jsr silup
        bcc :+
        jmp fail
:       lda sbuf
        sta bufn2
  .endif
        cli
        lda #2
        sta res
.elseif .defined(SDEV)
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
:       lda #2
        sta res
.endif
.ifdef LATE
        upload                  ; the old order, after the silencers (the lab control)
.endif
        inc res                 ; 3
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
        jsr hsup                ; mping holds DATA at once
        bcc :+
        jmp fail
:       inc res                 ; 4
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
.ifdef SIL
        jsr exits
.endif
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
        lda #10
        sta res                 ; 10: M-R $0500-$06FF back into RB, the silencers gone
        lda #0
        sta off
rb1:    lda off                 ; chunk 0..3: low byte (off & 1) x 128, high byte page + off / 2
        lsr a
        sta dhi
        lda #0
        ror a
        sta ptr                 ; the drive's low byte, and RB's
        ldx #15
        jsr CHKOUT
        bcc :+
        jmp fail
:       lda #'M'
        jsr CHROUT
        lda #'-'
        jsr CHROUT
        lda #'R'
        jsr CHROUT
        lda ptr
        jsr CHROUT
        lda dhi
        clc
        adc #$05
        jsr CHROUT
        lda #128
        jsr CHROUT
        jsr CLRCHN
        ldx #15
        jsr CHKIN
        bcc :+
        jmp fail
:       lda dhi
        clc
        adc #>RB
        sta ptr + 1
        ldy #0
rb2:    jsr CHRIN
        sta (ptr),y
        iny
        cpy #128
        bne rb2
        jsr CLRCHN
        inc off
        lda off
        cmp #4
        bne rb1
        lda #15
        jsr CLOSE
.ifdef SIL
        lda #7
        sta res
        ldx #3
        jsr CHKIN
        bcc :+
        jmp fail
:       jsr CHRIN
        sta hash
        jsr CLRCHN
        jsr bp4
        bcc :+
        jmp fail
:       lda #0
        sta STATUS
        ldx #4
        jsr CHKIN
        bcc :+
        jmp fail
:       ldy #0
mk:     jsr CHRIN
        sta mk2,y
        lda STATUS
        and #$bf                ; EOI aside
        ora mks
        sta mks
        iny
        cpy #8
        bne mk
        jsr CLRCHN
        lda #4
        jsr CLOSE
        lda #3
        jsr CLOSE
        ldx #14
        jsr CHKIN
        bcc :+
        jmp fail
:       ldy #0
er2:    jsr CHRIN
        sta err2,y
        iny
        cmp #$0d
        beq er3
        cpy #40
        bne er2
er3:    jsr CLRCHN
        lda #14
        jsr CLOSE
  .ifdef SDEV2
        lda #9
        sta res                 ; 9: SDEV2's error channel
        ldx #13
        jsr CHKIN
        bcc :+
        jmp fail
:       ldy #0
er4:    jsr CHRIN
        sta err3,y
        iny
        cmp #$0d
        beq er5
        cpy #40
        bne er4
er5:    jsr CLRCHN
        lda #5
        jsr CLOSE
        lda #13
        jsr CLOSE
  .endif
.endif
        lda #0
        sta res
fail:   sei
.ifdef SIL
        jsr exits               ; no silencer is left on the bus by a failure (harmless if none is)
.endif
        inc done
        jmp *

.ifdef SIL
; the exit signal: CLK and DATA held, ATN released, 4 frames (over 3: 59 ms); then the drives settle
exits:  lda PORT
        and #$07
        ora #$30
        sta PORT
        ldx #4
x4:     jsr frame
        dex
        bne x4
        lda PORT
        and #$07
        sta PORT
x5:     dex
        bne x5
        rts
.endif

.include "hstart.inc"

.ifdef SIL
; step 6's drive: A the device, X the command channel's logical file, Y the "#" channel's (also its
; secondary address); the marker (mkup) goes with the "#" channel 3 only
silset: sta sdv
        stx slc
        sty slh
        rts
; step 6: a silencer (A/X its address, Y its length) into a "#" buffer of sdv, started (hstart);
; sbuf the buffer number; carry set on a failure
suf:    rts                     ; carry set
silup:  sta su3 + 1
        stx su3 + 2
        sty sln
        lda slc
        ldx sdv
        ldy #15
        jsr SETLFS
        lda #0
        jsr SETNAM
        jsr OPEN
        bcs suf
        lda slh
        ldx sdv
        ldy slh
        jsr SETLFS
        lda #1
        ldx #<hashn
        ldy #>hashn
        jsr SETNAM
        jsr OPEN
        bcs suf
        ldx slh
        jsr CHKIN
        bcs suf
        jsr CHRIN
        sta sbuf
        jsr CLRCHN
        lda STATUS
        beq :+
        sec
        rts
:       lda slh
        cmp #3
        bne :+
        jsr mkup
        bcs su9
:       lda sbuf
        clc
        adc #3
        sta smw + 4
        sta sme + 4
        lda #0
        sta off
        sta smw + 3
su1:    ldx slc                 ; M-W, 30 bytes a command
        jsr CHKOUT
        bcs su9
        ldy #0
su2:    lda smw,y
        jsr CHROUT
        iny
        cpy #5
        bne su2
        lda sln
        sec
        sbc off
        cmp #30
        bcc :+
        lda #30
:       sta cnt
        jsr CHROUT
        ldx off
su3:    lda $ffff,x            ; the silencer's address, set above
        jsr CHROUT
        inx
        dec cnt
        bne su3
        stx off
        jsr CLRCHN
        lda STATUS
        bne su8
        lda off
        sta smw + 3
        cmp sln
        bcc su1
        ldx slc                 ; M-E
        jsr CHKOUT
        bcs su9
        ldy #0
su4:    lda sme,y
        jsr CHROUT
        iny
        cpy #5
        bne su4
        jsr CLRCHN
        jmp hstart
su8:    sec
su9:    rts
; step 6's marker: OPEN 4,SDEV,4,"#", its buffer number, B-P 4 0, the marker; carry set on a failure
mkup:
        lda #4                  ; the marker channel
        ldx #SDEV
        ldy #4
        jsr SETLFS
        lda #1
        ldx #<hashn
        ldy #>hashn
        jsr SETNAM
        jsr OPEN
        bcs mk9
        ldx #4
        jsr CHKIN
        bcs mk9
        jsr CHRIN
        sta bufm
        jsr CLRCHN
        lda STATUS
        bne mk8
        jsr bp4
        bcs mk9
        ldx #4
        jsr CHKOUT
        bcs mk9
        ldy #0
:       lda mark,y
        jsr CHROUT
        iny
        cpy #8
        bne :-
        jsr CLRCHN
        lda STATUS
        bne mk8
        clc
        rts
mk8:    sec
mk9:    rts
; B-P 4 0 on channel 14; carry set on a failure
bp4:    ldx #14
        jsr CHKOUT
        bcs bp9
        ldy #0
:       lda bpc,y
        jsr CHROUT
        iny
        cpy #bpce - bpc
        bne :-
        jsr CLRCHN
        clc
        lda STATUS
        beq bp9
        sec
bp9:    rts
bpc:    .byte "B-P 4 0"
bpce:
mark:   .byte "SILMARK", $a5
hashn:  .byte "#"
smw:    .byte "M-W", 0, 0
sme:    .byte "M-E", 0, 0
cnt:    .byte 0
silb:   .incbin "sil81.bin"
SILN    = * - silb
        .assert SILN < 256, error, "sil81 too long"
sdv:    .byte 0
slc:    .byte 0
slh:    .byte 0
sln:    .byte 0
sbuf:   .byte 0
  .ifdef SDEV2
sil2b:  .incbin "sil.bin"
SIL2N   = * - sil2b
        .assert SIL2N < 256, error, "sil too long"
  .endif
.elseif .defined(SDEV)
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
.ifdef SIL
bufn:   .byte 0
hash:   .byte 0
bufm:   .byte 0
mks:    .byte 0
mk2:    .res 8
err2:   .res 41
  .ifdef SDEV2
bufn2:  .byte 0
err3:   .res 41
  .endif
.endif
        .res <-*, 0
code:   .incbin "mping.bin"
        .res code + 256 - *, 0
pat:    .incbin "pat.bin"
