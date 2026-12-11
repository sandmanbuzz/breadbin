; hcap: capture the first 8 bytes after each of 64 syncs on the current track into $0400-$05FF, under
; the live DOS (hw4.py --hcap: the DOS has just read the track, so the head, density and motor are set).
; Each sync's 8 bytes as the drive's own reads see them (bvc per byte, as srv4's header code). M-E'd at
; $0300; read back by M-R.
VIA2 = $1c00
DATA = $1c01
        .org $0300
        sei
        lda $1c0b
        ora #$01
        sta $1c0b               ; ACR: port A latched at byte-ready (as srv4's init)
        lda #$ee
        sta $1c0c               ; PCR: read mode, byte-ready to V (the idle DOS may leave it off)
        lda VIA2
        ora #$04                ; motor on (it is still on after the DOS's read)
        sta VIA2
        ldy #0
rec:    bit VIA2
        bmi rec                 ; a sync
        lda DATA
        clv
        ldx #8
b:      bvc b
        clv
        lda DATA
st:     sta $0400, y
        iny
        dex
        bne b
        tya
        bne rec
        inc st + 2
        lda st + 2
        cmp #$06
        bne rec
        lda #$04
        sta st + 2              ; again next time
        cli
        rts
