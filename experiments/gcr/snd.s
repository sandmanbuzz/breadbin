; snd: send what rd decoded to the C64, in fast.km's byte protocol timing (the host reads at 16, 26,
; 37, 48 after go; we write at 6, 17, 27, 38 and busy at 49: src/mod/fast.s d_send).
;
; No tables: the port values are b, b>>3, b>>4 and b<<1 written by SAX with X = $0A (port bits 1, DATA,
; and 3, CLK; bit 4, ATN acknowledge, stays 0), so the wire carries the pairs (b1,b3) (b4,b6) (b5,b7)
; (b0,b2) of the byte as rd left it. The host's one 256-byte table (gen_tabs.snd_u) undoes the bit
; order, the inversion and rd's nibble permutation in one lookup.
;
; Order: d254..d0 by PLA (rd leaves SP at 0), then d255 (put into $0100 over the block id), then the
; checksum: 257 bytes. Runs in zero page (rd uses none), straight after rd with interrupts off.
; Lab code: no ATN check, no timeouts, the block id is not checked.
.setcpu "6502X"                ; SAX ($8F): stores A & X, flags untouched
.include "sndtab.inc"
PB = $1800

.macro wait n
        .if (n) & 1
        bit $00
        .repeat ((n) - 3) / 2
        nop
        .endrepeat
        .else
        .repeat (n) / 2
        nop
        .endrepeat
        .endif
.endmacro

zb   = $00
z1   = $01
z2   = $02
z3   = $03
n    = $04
ckd  = $05

        .org $0010
start:  sei
        lda PB                  ; the device number jumpers read back in bits 5 and 6
        and #$60
        ora #$01
        tay                     ; Y: the port as we wait for go (host DATA low); written, it releases all
        lda #$08
        sta PB                  ; CLK low: busy
hold:   lda PB                  ; until the host holds DATA
        lsr
        bcc hold
        lda RD_D255
        sta $0100               ; d255 comes after d0 (the 256th PLA)
        lda #0
        sta n
        sta ckd
        ldx #$0a
        pla
nx:     sta zb
        asl
        sta z3                  ; b<<1: b0, b2
        lda zb
        lsr
        lsr
        lsr
        sta z1                  ; b>>3: b4, b6
        lsr
        sta z2                  ; b>>4: b5, b7
        lda zb                  ; b: b1, b3
        sty PB                  ; ready: CLK released
sw:     cpy PB                  ; go?                               cycle 0
        beq sw
        sax PB                  ;                                   6
        lda z1
        wait 4
        sax PB                  ;                                   17
        lda z2
        wait 3
        sax PB                  ;                                   27
        lda z3
        wait 4
        sax PB                  ;                                   38
        lda #$08
        wait 5
        sta PB                  ; busy                              49
        dec n
        beq last
        pla
        jmp nx
last:   lda ckd
        bne fin
        inc ckd
        inc n                   ; 1: after the checksum, last again, and done
        lda RD_CK
        jmp nx
fin:    inc sdone
        jmp *
sdone:  .byte 0
end:
.assert end <= $0100, error, "snd: zero page only"
.assert >sw = >*, error, "snd: the timed branch crosses a page"
