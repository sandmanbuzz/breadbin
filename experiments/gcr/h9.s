; h9: the C64 side of the silencer lab (sil.s, test_gcr_write.Sil). Uses the stock KERNAL (banked in,
; its variables reset), not Breadbin: the lab takes the machine. Two entries, each ends at jmp * with
; done set and res 0 on success (else the step that failed):
;   p1: OPEN 2,9,2,"TEST,S,W" and write n1 bytes of the pattern (3 + 7 i); OPEN 3,9,3,"#" and read
;       the buffer number; OPEN 15,9,15; M-W sil (silb, siln bytes, poked by the test) into that
;       buffer, M-E it; the start handshake (DATA released, then the drive holds DATA, we hold CLK,
;       the drive releases DATA, we release CLK). Drive 9 is then silent and the bus belongs to the
;       ATN link.
;   p2: CLK and DATA held, ATN released, for wms x 993 cycles (1.01 ms PAL): the exit signal when long
;       enough. With fin 0 it ends there (the test checks that a short hold leaves drive 9 silent);
;       else it writes n2 more bytes to file 2, CLOSE 2, CLOSE 3; reads the error channel into err;
;       CLOSE 15.
SETLFS = $ffba
SETNAM = $ffbd
OPEN   = $ffc0
CLOSE  = $ffc3
CHKIN  = $ffc6
CHKOUT = $ffc9
CLRCHN = $ffcc
CHRIN  = $ffcf
CHROUT = $ffd2
IOINIT = $fda3
RESTOR = $fd15
STATUS = $90
PORT   = $dd00

        .org $c000
start:
p1:     ldx #$ff
        txs
        jsr init
        lda #1
        sta res
        lda #2
        ldx #9
        ldy #2
        jsr SETLFS
        lda #nm1e - nm1
        ldx #<nm1
        ldy #>nm1
        jsr SETNAM
        jsr OPEN
        bcc :+
        jmp fail
:
        ldx #2
        jsr CHKOUT
        bcc :+
        jmp fail
:
        lda n1
        ldx n1 + 1
        jsr wpat
        jsr CLRCHN
        inc res                 ; 2: the "#" channel
        lda #3
        ldx #9
        ldy #3
        jsr SETLFS
        lda #1
        ldx #<nm2
        ldy #>nm2
        jsr SETNAM
        jsr OPEN
        bcc :+
        jmp fail
:
        ldx #3
        jsr CHKIN
        bcc :+
        jmp fail
:
        jsr CHRIN
        sta bufn
        jsr CLRCHN
        lda STATUS
        beq :+
        jmp fail
:
        inc res                 ; 3: the command channel, M-W, M-E
        lda #15
        ldx #9
        ldy #15
        jsr SETLFS
        lda #0
        jsr SETNAM
        jsr OPEN
        bcc :+
        jmp fail
:
        lda bufn
        clc
        adc #3
        sta hi
        lda #0
        sta off
mw:     ldx #15
        jsr CHKOUT
        bcc :+
        jmp fail
:
        lda #'M'
        jsr CHROUT
        lda #'-'
        jsr CHROUT
        lda #'W'
        jsr CHROUT
        lda off
        jsr CHROUT
        lda hi
        jsr CHROUT
        lda siln
        sec
        sbc off
        cmp #32
        bcc mw1
        lda #32
mw1:    sta cnt
        jsr CHROUT
        ldx off
mw2:    lda silb,x
        jsr CHROUT
        inx
        dec cnt
        bne mw2
        stx off
        jsr CLRCHN              ; UNLISTEN: the drive runs the command
        lda STATUS
        beq :+
        jmp fail
:
        lda off
        cmp siln
        bcc mw
        inc res                 ; 4: M-E and the start handshake
        ldx #15
        jsr CHKOUT
        bcc :+
        jmp fail
:
        lda #'M'
        jsr CHROUT
        lda #'-'
        jsr CHROUT
        lda #'E'
        jsr CHROUT
        lda #0
        jsr CHROUT
        lda hi
        jsr CHROUT
        jsr CLRCHN
        sei
        ldx #0
        ldy #0
h0:     bit PORT                ; DATA released first: the DOS has let go of the bus
        bmi h05
        dex
        bne h0
        dey
        bne h0
        jmp fail
h05:    ldx #0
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
        bmi h4                  ; DATA released: silent
        dex
        bne h3
        dey
        bne h3
        jmp fail
h4:     lda PORT
        and #$07
        sta PORT                ; CLK released
        lda #0
        sta res
fail:   sei
        inc done
        jmp *

p2:     ldx #$ff
        txs
        sei
        cld
        lda #$37
        sta $01
        lda #5
        sta res
        lda PORT
        and #$07
        ora #$30
        sta PORT                ; CLK and DATA held, ATN released: the exit signal
        ldy wms
x1:     ldx #141                ; 993 cycles a pass
x2:     nop
        dex
        bne x2
        dey
        bne x1
        lda PORT
        and #$07
        sta PORT
        ldx #0
x3:     dex                     ; let it settle back into the DOS
        bne x3
        lda fin
        bne p2f
        lda #0
        sta res
        jmp fail                ; done: the hold only
p2f:    inc res                 ; 6: file 2 again
        ldx #2
        jsr CHKOUT
        bcc :+
        jmp fail
:
        lda n2
        ldx n2 + 1
        jsr wpat
        jsr CLRCHN
        lda STATUS
        beq :+
        jmp fail
:
        inc res                 ; 7: closes, the error channel
        lda #2
        jsr CLOSE
        lda #3
        jsr CLOSE
        ldx #15
        jsr CHKIN
        bcc :+
        jmp fail
:
        ldy #0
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
        jmp fail                ; done

; A/X bytes of the pattern to the current output; pat carries on between calls
wpat:   sta cnt
        stx cnth
        ora cnth
        beq wp9
wp1:    lda pat
        jsr CHROUT
        clc
        adc #7
        sta pat
        lda cnt
        bne wp2
        dec cnth
wp2:    dec cnt
        lda cnt
        ora cnth
        bne wp1
wp9:    rts

init:   sei
        cld
        lda #$2f
        sta $00
        lda #$37
        sta $01
        jsr IOINIT
        lda #$7f
        sta $dc0d
        sta $dd0d
        lda $dc0d
        lda $dd0d
        lda #0
        sta $d01a
        ldx #$90
        lda #0
i1:     sta $00,x
        inx
        bne i1
i2:     sta $0200,x
        inx
        bne i2
        jsr RESTOR
        lda #3
        sta pat
        rts

nm1:    .byte "TEST,S,W"
nm1e:
nm2:    .byte "#"
n1:     .word 300
n2:     .word 200
wms:    .byte 60
fin:    .byte 1
bufn:   .byte 0
hi:     .byte 0
off:    .byte 0
cnt:    .byte 0
cnth:   .byte 0
pat:    .byte 0
res:    .byte 0
done:   .byte 0
err:    .res 41
siln:   .byte 0
silb:   .res 200
