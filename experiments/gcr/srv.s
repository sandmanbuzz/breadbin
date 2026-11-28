; srv: the lab's drive server (docs/design/fast2.md step 2). Reads a set of sectors of the track under
; the head in the order their headers come round, and sends each to the host as it is decoded: the
; sector number, d254..d0, d255, the checksum (258 bytes, the byte protocol of snd; with PAIRS defined,
; two bytes a handshake, sndwin2.inc). Done when the set
; is empty: `done` set, CLK left held (busy).
;
; Lab code: no timeouts (a sector that is not on the track hangs it), no id or header checksum compare,
; no ATN check. The head must be on the track and the density set (seek.s); rd's tables built (gen_rd).
; In (zero page, poked by the host): trkp = rd_perm(track), nwant, want[0..nwant-1] = rd_perm(sector).
;
; Drive memory (read mode, fast2.md): zero page holds the variables, the send code and the set; the
; stack page the output; $0200 the reader; $0300-$078E the tables. Entry: start, in zero page.
;
; Header. A sync, then the raw GCR bytes o0..o4 of $08, checksum, sector, track: o0 is $52 for a
; header ($55 for a data block). Sector and track are decoded with rd's tables (byte2 = T4[o2&$0F] ^
; T5[o3], byte3 = T6[o3&$03] + T7[o4] + 1) and compared in their permuted form. The work after o4 is
; under 300 cycles (the set search is 11 a sector, 21 at most); the data block's sync is 14 bytes on
; (at least 364).
.setcpu "6502X"
.include "rdtabs.inc"
VIA2 = $1c00
DATA = $1c01
DDRA = $1c03
PCR  = $1c0c
PB   = $1800

zb    = $00                     ; sndwin.inc's
z1    = $01
zb2   = $01                     ; sndwin2.inc's (PAIRS)
z2    = $02
z3    = $03
n     = $04                     ; bytes left in this stage
stg   = $05                     ; the send stage: 0 the sector, 1 the stream, 2 the checksum
exps  = $06                     ; the port value for ready
secp  = $07                     ; the sector being sent (permuted)
o2    = $08
o3    = $09
trkp  = $0a
nwant = $0b
want  = $e0                     ; up to 21 (zone 3), unordered; a hit is replaced by the last
WANT_MAX = 21

.macro startcode
        sei
        cld
        lda $1c0b
        ora #$01
        sta $1c0b               ; ACR: port A latched at byte-ready
        lda VIA2
        ora #$04
        sta VIA2                ; motor on
        lda #$ee
        sta PCR                 ; read mode, byte-ready to V
        lda #0
        sta DDRA
        lda PB                  ; the device number jumpers read back in bits 5 and 6
        and #$60
        ora #$01
        sta exps
        lda #$08
        sta PB                  ; CLK held: busy
hold:   ldx #8                  ; until the host holds DATA: 8 samples in a row, 17 cycles apart, so
hold1:  lda PB                  ; a silenced drive's 13-cycle DATA glitch (sil.s), with up to 3 us of
        lsr                     ; slow rise, covers at most one
        bcc hold
        nop
        nop
        dex
        bne hold1
        jmp next
.endmacro

        .org $0010
zstart:
.ifdef ATNL
; The ATN link (fast2.md, Krill's shape): the host clocks every bit pair by flipping ATN (asserted,
; released, asserted, released a byte); the drive answers each flip with one port write: (b1,b3) with
; ATNA set, (b5,b7) ATNA clear, (b0,b2) set, (b4,b6) clear (gen_tabs.SND_KA), so ATNA follows ATN and
; the auto-ack never pulls DATA. No window: the host reads 15 cycles or more after its flip, whatever
; it was doing; the drive answers within 14 (fast2.md step 2c: about 14.1 us measured) (bit/bpl, sta). The host's gap into a flip must be at least
; the drive's preparation before that poll plus 10: 8 and 6 inside a byte, 13 into the loop's first
; byte (dey, bne), 18 into d255 (pla, jsr) and 20 into the checksum (rts, lda abs, jsr). Stream: the sector, 256 PLAs (d254..d0,
; d255), the checksum; then busy (CLK held) on the host's ack flip, ATNA cleared when it releases ATN.
.macro pairs4
.local p0, p1, p2, p3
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
.endmacro
sgo:    lda secp
        tax
        ora #$10
        ldy exps
        sty PB                  ; ready: CLK released
        ldy #128
        jmp lpa                 ; no jsr: it would push over d255 ($0100) and d0 ($01FF)
lp:     pla
        tax
        ora #$10
lpa:    pairs4                  ; (sector, d254), (d253, d252) .. (d1, d0)
        pla
        tax
        ora #$10
        pairs4
        dey
        bne lp
        pla                     ; d255, from $0100
        jsr send1
        lda ck
        jsr send1
        lda #$18                ; busy: CLK held, ATNA for the ack
e0:     bit PB
        bpl e0
        sta PB
        lda #$08
e1:     bit PB                  ; ATN released: ATNA clear
        bmi e1
        sta PB
        jmp next
send1:  tax
        ora #$10
sv0:    pairs4
        rts
.elseif .defined(PAIRS)
; Two bytes a handshake (sndwin2.inc): (sector, d254), 127 pairs, (d255, checksum): n counts handshakes.
sgo:    ldy exps
        ldx #$0a
        lda #128
        sta n
        lda #0
        sta stg
        pla
        sta zb2
        lda secp
        sta zb
        .include "sndwin2.inc"
        dec n
        beq last
        pla
        sta zb
        pla
        sta zb2
        lda zb
        jmp nx2
last:   lda stg
        bne l2
        inc stg
        inc n
        pla                     ; d255
        sta zb
        lda ck
        sta zb2
        lda zb
        jmp nx2
l2:     jmp next
.else
sgo:    ldy exps
        ldx #$0a
        lda #1
        sta n
        lda #0
        sta stg
        lda secp
        .include "sndwin.inc"
        dec n
        beq last
        pla
        jmp nx
last:   ldx stg
        inc stg
        cpx #1
        bcs l1
        ldx #$0a                ; the sector is out: the stream, 256 bytes (n is 0), d255 the last
        pla
        jmp nx
l1:     bne l2
        inc n                   ; the checksum, one byte
        ldx #$0a
        lda ck
        jmp nx
l2:     jmp next
.endif
.ifndef ATNL
start:  startcode
.endif
zend:
.assert zend <= want, error, "srv: the send code runs into the set"
.assert want + WANT_MAX <= $100, error, "srv: the set leaves zero page"
.assert nwant < zstart, error, "srv: the variables run into the code"

        .org $0200
next:   lda nwant
        bne find
        inc done
        jmp *
find:   bit VIA2                ; a sync
        bmi find
        lda DATA
        clv
h0:     bvc h0
        clv
        lda DATA
        cmp #$52                ; a header?
        bne find
h1:     bvc h1                  ; o1: not needed, but read: a latched PA holds until it is read
        clv                     ; (a real 6522 latches nothing new while the CA1 flag is set)
        lda DATA
h2:     bvc h2
        clv
        lda DATA
        sta o2
h3:     bvc h3
        clv
        lda DATA
        sta o3
h4:     bvc h4
        clv
        ldy DATA                ; o4
        and #$03                ; A is o3
        tax
        lda T6,x
        sec
        adc T7,y                ; rd_perm(track)
        cmp trkp
        bne find
        lda o2
        and #$0f
        tax
        lda T4,x
        ldx o3
        eor T5,x                ; rd_perm(sector)
        ldx nwant
sl:     cmp want-1,x
        beq hit
        dex
        bne sl
        beq find
hit:    sta secp
        ldy nwant
        lda want-1,y
        sta want-1,x
        dec nwant
        .include "rdloop.inc"
        lda d255
        sta $0100               ; over the block id: the 256th PLA
        jmp sgo
d255:   .byte 0
ck:     .byte 0
done:   .byte 0
end:
.assert end <= $0300, error, "srv: the page runs into the tables"
.ifdef ATNL
        .org $07a0              ; gen_rd's H block, dead once the tables are built
hi:
start:  startcode
hiend:
.assert hiend <= $0800, error, "srv: start leaves the table pages"
.endif
