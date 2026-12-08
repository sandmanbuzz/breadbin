; fs5: srv5's fast stage (fast2.md, "Fixed cost (lane G)"). boot.s's slow stream carries only srv5's page 6
; (ld0, rcv) and this, then JSRs here; the rest of srv5 and kr's tables come as NFC chunks by rcv (W2's
; up-link, about 117 cycles a byte against boot.s's 1,000), each after a preamble as srv5's cmd takes one
; (ATN asserted: ATNA; released: lines released). fs5tab.inc (ldtool): tn (-n, 0: 256), tl/th (the
; address less that, as a LOAD's want[17..18]); the last chunk is page 5 (this code) and jumps to START
; (srv5's init, which builds hi again and goes to idle). No check here: as boot.s's stream, a wrong byte
; is the host's to find (it reads only checked blocks); under RES, what only residency runs is srv5 init's
; (its check sums the whole upload as placed: srv5.s ckt, ldtool res_check). Defines: srv5's RCV, RS, RJ, EX, HI, START, T.
PB   = $1800

        .org $0500
start:  lda PB                  ; hi and ex's operand as srv5's init builds them (K: ATN, ATNA, the jumpers)
        and #$60
        sta T
        asl
        ora T
        ora #$90
        sta T
        ldx #15
ih:     txa
        asl
        asl
        asl
        asl
        eor T
        sta HI,x
        dex
        bpl ih
        lda #<HI
        sec
        sbc T
        sta EX + 1
        lda #>HI
        sbc #0
        sta EX + 2
        lda #<nx
        sta RJ + 1
        lda #>nx
        sta RJ + 2
nx:     ldx #0                  ; the chunk (counts itself)
        inc nx + 1
        cpx #NFC - 1
        bne n1
        lda #<START             ; the last (page 5: over this code) jumps to srv5's init
        sta RJ + 1
        lda #>START
        sta RJ + 2
n1:     lda tl,x
        sta RS + 1
        lda th,x
        sta RS + 2
        ldy tn,x
w0:     bit PB
        bpl w0                  ; the preamble: ATN asserted
        lda #$10
        sta PB                  ; ATNA
w1:     bit PB
        bmi w1                  ; released
        lda #0
        sta PB
        jmp RCV                 ; the host's first flip is 90 or more after the release
        .include "fs5tab.inc"
end:
