; busscan: which device numbers answer LISTEN on the serial bus, and what each one is (margin.py --scan;
; fast2.md path step 3). For devices 4 to 30: LISTEN, SECOND 15, UNLISTEN, and STATUS into st + dev
; (bit 7 set: device not present). Then, for each present device, the identification bytes Krill's
; installer reads ("Loader by Krill", studied): M-R $E5C6 ('4' on the 1541 family, '7' on a 1570/71) into
; e5 + dev and M-R $A6E9 ('8' on a 1581) into a6 + dev. Then done 1.
SETLFS = $ffba
SETNAM = $ffbd
OPEN   = $ffc0
CLOSE  = $ffc3
CHKIN  = $ffc6
CLRCHN = $ffcc
CHRIN  = $ffcf
LISTEN = $ffb1
SECOND = $ff93
UNLSN  = $ffae
STATUS = $90

        .org $07ff
        .word $0801
        .word bend, 10
        .byte $9e, "2061", 0
bend:   .word 0
start:  ldx #120                ; a drive the reset woke up finishes its start
w0:     lda $d012
        bne w0
w1:     lda $d012
        beq w1
        dex
        bne w0
        lda #4
        sta dev
lp:     lda #0
        sta STATUS
        lda dev
        jsr LISTEN
        lda #$6f
        jsr SECOND
        jsr UNLSN
        ldx dev
        lda STATUS
        sta st,x
        inx
        stx dev
        cpx #31
        bne lp
        lda #4
        sta dev
id:     ldx dev
        lda st,x
        bmi idn
        lda #$c6
        ldy #$e5
        jsr mr
        ldx dev
        sta e5,x
        lda #$e9
        ldy #$a6
        jsr mr
        ldx dev
        sta a6,x
idn:    inc dev
        lda dev
        cmp #31
        bne id
        inc done
        jmp *

; one byte of drive memory at Y:A by M-R on the command channel; A the byte ($00 and STATUS on a failure)
mr:     sta cmd + 3
        sty cmd + 4
        lda #15
        ldx dev
        ldy #15
        jsr SETLFS
        lda #cmde - cmd
        ldx #<cmd
        ldy #>cmd
        jsr SETNAM
        jsr OPEN
        bcs mr9
        ldx #15
        jsr CHKIN
        bcs mr9
        jsr CHRIN
        pha
        jsr CLRCHN
        lda #15
        jsr CLOSE
        pla
        rts
mr9:    jsr CLRCHN
        lda #15
        jsr CLOSE
        lda #0
        rts

cmd:    .byte "M-R", 0, 0, 1
cmde:
dev:    .byte 0
done:   .byte 0
st:     .res 31
e5:     .res 31
a6:     .res 31
