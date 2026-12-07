; boot: the v2 bootstrap (fast2.md path step 4). M-W into the kernel's "#" buffer ($0500), M-E. Under
; the live DOS only DOS buffers may be written, so this takes the drive (SEI, its own stack), moves its
; body into the stack page above gen_rd's room and from there receives the image, clocked by the host on
; CLK with the bit on DATA (no ATN: the other drives are still in their DOS and would take ATN as a
; command). Saves the DOS's track for drive 0 ($22) at btrk for the server.
; Start: DATA held ("up"); the host holds CLK; DATA released; the host releases CLK (hstart.inc's hsup).
; Bits: each CLK edge (held, released, ...) is one bit, DATA held = 1, read after the edge; LSB first.
; Records: hi, lo, n, n bytes to hi:lo (n 0: 256 is not needed, so n 0 means JSR hi:lo instead, and
; the next record follows its RTS). The image's last record JSRs the server, which never returns.
PB   = $1800
BODY = $0180                    ; gen_rd has $0100-$0179; the stack stays at $01FF down
btrk = $fd                      ; srv4's BTRK; $FD-$FF: above srv4's command ($E0-$F9) and its ph1, ho1, hk ($FA-$FC)
v    = $fe
lst  = $ff

        .org $0500
start:  sei
        ldx #bend - BODY - 1
cp:     lda body,x
        sta BODY,x
        dex
        bpl cp
        txs                     ; X is $FF
        jmp BODY
body:
        .org BODY
        lda $22
        sta btrk
        lda $1c00
        ora #$0c                ; motor and LED on: it spins up during the stream, so the server's first
        sta $1c00               ; READ finds it running (srv5 turns it off after 1.5 s without a session)
        lda #$02
        sta PB                  ; up
h1:     lda PB
        and #$04
        beq h1                  ; the host holds CLK
        lda #0
        sta PB                  ; released: CLK and DATA
        sta lst                 ; the last edge's level: CLK released ($FF is the DOS's, not ours)
h2:     lda PB
        and #$04
        bne h2                  ; the host lets CLK go: last edge level 0
rec:    jsr rb
        sta st+2
        sta jp+2
        jsr rb
        sta st+1
        sta jp+1
        jsr rb
        tax
        beq jp
        ldy #0
l2:     jsr rb
st:     sta $ffff,y
        iny
        dex
        bne l2
        beq rec
jp:     jsr $ffff
        jmp rec
rb:     lda #$80                ; a sentinel: out into C after the eighth bit
        sta v
r1:     lda PB
        eor lst
        and #$04
        beq r1                  ; no edge yet
        eor lst
        sta lst                 ; this edge's CLK level
        lda PB
        lsr                     ; DATA into C
        ror v
        bcc r1
        lda v
        rts
bend:
.assert bend <= $01f0, error, "boot: the body runs into the stack"
