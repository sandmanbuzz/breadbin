; Lab: write one data block, GCR already encoded, to the sector whose header (10 GCR bytes) is at HDR.
; Hunts for that header on the current track, skips the 9-byte gap, writes 5 sync bytes, the 325 bytes
; at BLK and two gap bytes, then drops back to read mode. Same timing the DOS write job uses.
HDR  = $0400
BLK  = $0500
DONE = $0003
VIA2 = $1c00
DDRA = $1c03
PCR  = $1c0c

        .org $0300
        sei
        lda VIA2
        ora #$04
        sta VIA2                ; motor on
        lda #$ee
        sta PCR                 ; read mode, byte-ready to V
find:   bit VIA2
        bmi find                ; sync
        lda VIA2+1
        clv
        ldx #0
hd:     bvc hd
        clv
        lda VIA2+1
        cmp HDR,x
        bne find
        inx
        cpx #10
        bne hd
        ldx #9                  ; the gap
gap:    bvc gap
        clv
        dex
        bne gap
        lda #$ff
        sta DDRA                ; port A to output
        lda PCR
        and #$1f
        ora #$c0
        sta PCR                 ; write mode
        lda #$ff
        sta VIA2+1              ; first sync byte
        ldx #5
        clv
sy:     bvc sy
        clv
        dex
        bne sy
        ldy #0
        lda BLK
        sta VIA2+1              ; byte 0 (the loop below sends byte y+1 each pass)
        iny
w1:     bvc w1
        clv
        lda BLK,y
        sta VIA2+1
        iny
        bne w1                  ; bytes 1..255
w2:     bvc w2
        clv
        lda BLK+256,y
        sta VIA2+1
        iny
        cpy #69
        bne w2                  ; bytes 256..324
        lda #$55
w3:     bvc w3
        clv
        sta VIA2+1              ; the last data byte goes out at this edge, then 2 gap bytes
        ldx #2
w4:     bvc w4
        clv
        dex
        bne w4
w5:     bvc w5
        lda PCR
        ora #$e0
        sta PCR                 ; read mode again
        lda #0
        sta DDRA
        lda #1
        sta DONE
        jmp *
