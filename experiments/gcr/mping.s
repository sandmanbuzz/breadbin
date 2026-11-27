; mping: the drive side of the ATN-link margin probe (margin.py, fast2.md). Uploaded by M-W to $0500
; with its pattern at $0600, started by M-E, returns to the DOS by RTS. It answers every ATN flip with
; srv's ATNL answer (pairs4, copied: bit/bpl, sta), streaming the 256-byte pattern npass times; the
; host stores a raw $DD00 sample G cycles after each flip, so the late answers at a given G are counted.
; Start: DATA held; the host holds CLK; DATA released; the host releases CLK; the first flip asserts ATN.
; Preparation before a poll: 13 cycles inside the loop, 21 at a pass end (the host leaves 40 or more).
PB = $1800

        .org $0500
start:  php
        sei
        lda #$02
        sta PB                  ; DATA held: ready
hs:     lda PB
        and #$04
        beq hs                  ; until the host holds CLK
        lda #$00
        sta PB                  ; DATA released, ATNA off (ATN released)
hw:     lda PB
        and #$04
        bne hw                  ; until the host releases CLK
        ldy #0
lp:     lda pat,y
        tax
        ora #$10
p0:     bit PB                  ; ATN asserted?
        bpl p0
        sta PB                  ; b1, b3; ATNA
        lsr
        lsr
        lsr
        lsr
p1:     bit PB                  ; released?
        bmi p1
        sta PB                  ; b5, b7
        txa
        asl
        ora #$10
p2:     bit PB
        bpl p2
        sta PB                  ; b0, b2; ATNA
        lsr
        lsr
        lsr
        lsr
p3:     bit PB
        bmi p3
        sta PB                  ; b4, b6
        iny
        bne lp
        dec npass
        bne lp
        lda #$00
        sta PB
        plp
        rts
npass:  .byte 16
end:
        .assert >p0 = >p3, error, "the polls must not cross a page"
        .assert end <= $0600, error, "mping overlaps its pattern"
pat     = $0600
