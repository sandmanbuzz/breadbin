; kr: read one sector, GCR decoded on the fly, with tables in one page and 59 bytes of zero page
; (kr_tabs.py). Lab code: entry hunts the header at `hdr` (10 raw GCR bytes, reversed), no timeouts.
;
; The loop is Krill's (loader v194, src/drives/drivecode1541.s, readloop..jmp readloop11): its cycle
; positions are his, proven on real drives at every bit rate, and at bit rate %11 its 130 cycles a group
; have no slack. Ours differs where our output code does (kr_tabs.py): byte2 is EOR, byte3's tail is
; LDY #K6 / LDA T7,X / CLV, and his running checksum (an XOR, meaningless under our nonlinear nibble map)
; is padding of the same 17 cycles; the host checks the block's XOR. Entry and exit are ours.
;
;   Loader by Krill. Copyright 2022 Gunnar Ruthenberg.
;   Redistribution and use in source and binary forms, with or without modification, are permitted
;   provided that the following conditions are met: 1. Redistributions of source code must retain the
;   above copyright notice, this list of conditions and the following disclaimer. 2. Redistributions in
;   binary form must reproduce the above copyright notice in an appropriate form, e.g., "Loader by
;   Krill" displayed anywhere in the actual production itself and/or accompanying documentation
;   contained in the official release archive or disk images. 3. Neither the name of the copyright
;   holder nor the names of its contributors may be used to endorse or promote products derived from
;   this software without specific prior written permission. THIS SOFTWARE IS PROVIDED BY THE
;   COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT
;   NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
;   DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT,
;   INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
;   PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
;   INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
;   LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
;   SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
;
; Memory while we own the drive (the DOS is gone; leave by reset):
;   $0004-$007D  T2, T4, T5 (zero page, interleaved; kr_tabs.zp_entries)
;   $0080-$00E4  the loop (self-modifying: SAX writes table indices into operands)
;   $0100-$01FF  the output, by PHA from SP $FF: data byte i at $01FF - i (d255 at $0100)
;   $0300        entry, exit, density patching
;   KR_PAGE      T0, T1, T3, T6, T7 (156 bytes; 100 free in holes)
; Out: $0100-$01FF, ck = rd_perm(the block's checksum byte), done = 1.
;
; Illegal opcodes: LAX abs ($AF) A = X = mem; SAX zp ($87) mem = A & X; ALR imm ($4B) A = (A & imm) >> 1;
; ARR imm ($6B) A = (A & imm) ror 1 through C, C = bit 6, V = bit 6 ^ bit 5.
.setcpu "6502X"
VIA2 = $1c00
DATA = $1c01
DDRA = $1c03
PCR  = $1c0c
.include "kr_tabs.inc"

        .org $0080
        .include "krloop.inc"
.assert zend <= $0100, error, "kr: loop past zero page"

        .org $0300
start:  sei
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
        lda VIA2
        and #$60
        lsr
        lsr
        lsr
        lsr
        lsr
        tax                     ; bit rate 0..3
        lda dsw0,x
        sta densityswt
        lda dsw1,x
        sta densityswt + 1
        lda dbr,x
        sta bitrateswt + 1
        lda d11,x
        sta densty11sw
        lda dpad,x
        sta pad
find:   bit VIA2                ; wait for a sync
        bmi find
        lda DATA
        clv
        ldx #9
hd:     bvc hd                  ; the ten header bytes, compared raw
        clv
        lda DATA
        cmp hdr,x
        bne find
        dex
        bpl hd
sy:     bit VIA2                ; the data block's sync
        bmi sy
        lda DATA
        clv
w0:     bvc w0
        clv
        lda DATA                ; o0: $07's first five bits and three of d0's
        cmp #$55
        bne find
w1:     bvc w1
        clv
        lda DATA                ; o1
        ldx #%00111110
        sax decode2 + 1
        lsr                     ; C = q3hi
        ldx #$ff
        txs
w2:     bvc w2                  ; o2's byte-ready; read it 14 (%11) or 16 cycles on, where the loop does
pad:    .byte $ea, $ea, $ea     ; %11: nop $eaea (4); else three nops (6)
        jmp readdata
dataread:                       ; the last group: d255 pushed, o2 has the checksum's high quintet's tail
        lda DATA
        arr #%11110000
        tay
        ldx z:decode2 + 1
        lda $00,x
        eor KR_PAGE + KR_B3,y
        sta ck
        inc done
        jmp *
dsw0:   .byte $50, $50, $50, $70
dsw1:   .byte $fe, $fe, $fe, <(readloop11 - (densityswt + 2))
dbr:    .byte <(readloop00 - (bitrateswt + 2)), <(readloop01 - (bitrateswt + 2))
        .byte <(readloop10 - (bitrateswt + 2)), <(readloop11 - (bitrateswt + 2))
d11:    .byte $70, $70, $70, $f0
dpad:   .byte $ea, $ea, $ea, $0c
hdr:    .res 10
ck:     .byte 0
done:   .byte 0
end:
