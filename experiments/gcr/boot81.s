; boot81: the 1581's bootstrap (boot.s's, for the CIA: PB $4001, the same CLK/DATA bit layout). M-W into buffer 6
; ($0900, srv81's LO page, which gen rebuilds), M-E; the DOS's stack is kept (srv81's QUIT returns on it), so
; nothing here touches S. The host then clocks records in (hi, lo, n, n bytes; n 0: JMP hi:lo, the server's
; start); no ATN. Start: DATA held ("up"); the host holds CLK; DATA released; the host releases CLK.
; Bits: each CLK edge is one bit, DATA held = 1, read after the edge; LSB first.
PB   = $4001
v    = $0800                    ; srv81's VARS page, not the DOS's zero page
lst  = $0801

        .org $0900
start:  sei
        lda $4000
        and #$fb
        sta $4000               ; motor on (the DOS's $CBB1): it spins up during the stream
        lda #$02
        sta PB                  ; up
h1:     lda PB
        and #$04
        beq h1                  ; the host holds CLK
        lda #0
        sta PB                  ; released: CLK and DATA
        sta lst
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
jp:     jmp $ffff
rb:     lda #$80
        sta v
r1:     lda PB
        eor lst
        and #$04
        beq r1
        eor lst
        sta lst
        lda PB
        lsr
        ror v
        bcc r1
        lda v
        rts
.assert * <= $0980, error, "boot81: runs into the stream's room"
