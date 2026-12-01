; up5: the W2 lab's echo (fast2.md): a LOAD by the up-link puts 256 bytes at $0100 and jumps here; busy,
; then the page goes out as a block, as probe5's map does (d255 at $0100). Defines: SGO (srv5's send).
SECP  = $01
NWANT = $0703                   ; srv5's CMDB + 3 (KR_PAGE $0700)
PB    = $1800
        .org $0600
start:
        lda #$08
        sta PB                  ; busy
        lda #0
        sta NWANT               ; the send ends in idle
        tax
        txs                     ; the send's PLAs from $0101
        lda #$21                ; RDP0: sector 0 to the host
        sta SECP
        jmp SGO
.assert * <= RCV, error, "up5: past the write's tail (srv5's RCV)"
