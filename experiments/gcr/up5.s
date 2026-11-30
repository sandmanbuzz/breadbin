; up5: the W2 up-link lab (fast2.md): 256 bytes from the host into the stack page, sent back as a block.
; LOAD 1 puts it at BUF (jump idle); LOAD 2 (one byte, jump here) is followed by h4's fsend. A byte is 4
; ATN flips (assert, release, assert, release); each carries a pair on DATA and CLK, set by the host's
; same store. ATNA follows each edge (the drive's own XOR, and the silencers', pull DATA until then); the
; pair is read UD cycles after the mirror's write, 12 + UD after the edge's poll read (16 to 22 at UD 4:
; sil.s's DATA glitch ends by 13). n from r1 and r2: bit 0 DATA@1, bit 1 DATA@2, bit 2 CLK@1,
; bit 3 CLK@2 (PB's outputs, bits 1 and 3, read 0). Unmasked: r1 | r2 << 1 is K | n with K constant (ATN,
; ATNA, the jumpers), and the byte is (K | n2) ^ hi[n1], hi[n] = n << 4 ^ K. Byte i lands at $0100 + i;
; then busy, and the page goes out as probe5's map does. Defines: SGO (srv5's send).
.include "wait.inc"
SECP  = $01
NWANT = $0703                   ; srv5's CMDB + 3 (KR_PAGE $0700)
PB    = $1800
t     = $3e                     ; LOAD's pointer, free once the LOAD has jumped
u     = $3f
.ifndef UD
UD = 4
.endif

        .org $0600
start:  lda #$02
        sta PB                  ; DATA held until it listens: h4 waits for the release (rb leaves it free)
        lda PB                  ; K: the bits a pair's read carries besides the data (ATN, ATNA, the
        and #$60                ; device jumpers, from r1 and r2 << 1); hi[n] = n << 4 ^ K cancels them
        sta t
        asl
        ora t
        ora #$90
        sta t
        ldx #15
hk:     txa
        asl
        asl
        asl
        asl
        eor t
        sta hi,x
        dex
        bpl hk
        lda #<hi                ; ex indexes by K | n1
        sec
        sbc t
        sta ex+1
        lda #>hi
        sbc #0
        sta ex+2
        ldy #0
        sty PB                  ; DATA released: listening
f1:     bit PB
        bpl f1                  ; ATN asserted
        ldx #$10
        stx PB                  ; ATNA
        wait UD
        lda PB
        sta t
f2:     bit PB
        bmi f2                  ; released
        ldx #0
        stx PB
        wait UD
        lda PB
        asl
        ora t
        tax                     ; K | n1
f3:     bit PB
        bpl f3
        lda #$10
        sta PB
        wait UD
        lda PB
        sta u
f4:     bit PB
        bmi f4
        lda #0
        sta PB
        wait UD
        lda PB
        asl
        ora u                   ; K | n2
ex:     eor $ffff,x
        sta $0100,y
        iny
        bne f1
        lda #$08
        sta PB                  ; busy
        lda #0
        sta NWANT               ; the send ends in idle
        tax
        txs                     ; the send's PLAs from $0101; d255 is $0100
        lda #$21                ; RDP0: sector 0 to the host
        sta SECP
        jmp SGO
hi:     .res 16
.assert * <= $06ff, error, "up5: past $06FE (LOAD 2's byte)"
