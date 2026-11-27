; busscan: which device numbers answer LISTEN on the serial bus (margin.py --scan). For devices 4 to 30:
; LISTEN, SECOND 15, UNLISTEN, and STATUS into st + dev (bit 7 set: device not present). Then done 1.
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
        inc done
        jmp *
dev:    .byte 0
done:   .byte 0
st:     .res 31
