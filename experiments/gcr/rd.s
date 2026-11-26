; rd: read one sector with the GCR decoded on the fly, into the stack page.
;
; Lab code: no timeouts. With the header absent, the wrong density (bits 5-6 of $1C00, left by seek.s)
; or no byte-ready after the sync it waits forever; a reader for the kernel needs a sync or revolution
; count. Entry: hdr poked (10 raw GCR bytes, reversed); `done` is the host's to clear before a run.
;
; Drive memory while we own it (the DOS is gone; leave by reset):
;   $0100-$01FF  the output, by PHA: SP starts at 0, so byte i of the frame ($07, d0..d254) lands at
;                $0100 - i (mod 256): $07 at $0100, d0 at $01FF, d254 at $0101. SP is the loop counter.
;   $0200        this code (one page; hdr, d255 and ck live at its end)
;   $0300-$078E  T0..T7, packed (gen_tabs.rd_layout; addresses from rdtabs.inc)
;
; Decoding. Every output byte is two table lookups indexed by raw GCR bytes, combined by ADC or EOR:
;   byte0 = T0[o0]     + T1[o1]        byte1 = T2[o1] ^ T3[o2]
;   byte2 = T4[o2&$0F] ^ T5[o3]        byte3 = T6[o3 & $03] + T7[o4]
; The result is rd_perm(data byte): both nibbles through a fixed permutation (RD_SIG, RD_TAU), which is
; what makes every split quintet separable; the transfer undoes it with its nibble tables. The masks
; are SBX (A & X - imm into X: LDA #mask; SBX #0), which sets the carry; so the carry is 1 throughout:
; SEC before the loop, and the tables are biased (gen_tabs.RD_BIAS) so that both ADCs take 1 and give 1.
;
; Sync. Every byte waits on byte-ready (BVC), so the zone does not matter and drift (disk speed) costs
; nothing. Cycles per segment with the BVC falling through, page crossings of the actual layout
; included: 13, 17-19, 24, 23-24, 20-21, a group of 97-101 (130 at 26 cycles a byte, 126 at 3% fast).
; With the BVC's detection delay a long segment can end a few cycles late; segments 4 and 0 win it back
; within the group (model: 8 cycles of slack or more at zone 26, 3% fast).
; V is also the ALU's overflow flag. byte0's ADC never overflows on valid GCR, so it clears V in place of
; a CLV; byte3's can, so a CLV follows it. Either ADC wipes a byte-ready that lands between its byte's
; BVC and itself: each sits 8 cycles after its byte's read, a byte period before the next.
; Invalid GCR (a bad bit) is not detected: a wrong index can overflow byte0's ADC (V set, so the next BVC
; falls through and the stream slips a byte) or leave the carry 0. The block still ends and `done` is
; set; the caller must compare the XOR of the data with `ck` and take a mismatch as a read error.
;
; Illegal opcode: SBX imm ($CB), X = (A & X) - imm, flags as CMP.
VIA2 = $1c00
DATA = $1c01
DDRA = $1c03
PCR  = $1c0c
.include "rdtabs.inc"

        .org $0200
start:  sei
        cld                     ; the ADCs are binary
        lda $1c0b
        ora #$01
        sta $1c0b               ; ACR: port A latched at byte-ready (the DOS sets it too; we rely on it)
        lda VIA2
        ora #$04
        sta VIA2                ; motor on
        lda #$ee
        sta PCR                 ; read mode, byte-ready to V
        lda #0
        sta DDRA
find:   bit VIA2                ; wait for a sync
        bmi find
        lda DATA
        clv
        ldx #9
hd:     bvc hd                  ; the ten header bytes, compared raw
        clv
        lda DATA
        cmp hdr,x               ; stored reversed
        bne find
        dex
        bpl hd
ws:     bit VIA2                ; the data block's sync
        bmi ws
        lda DATA
        clv
        ldx #0
        txs                     ; first PHA to $0100; 64 groups bring SP back to 0
        sec                     ; the carry stays 1 (see above)
loop:
w0:     bvc w0
        clv
        ldy DATA                ; o0
        lda T0,y
w1:     bvc w1
        ldx DATA                ; o1
        adc T1,x                ; never overflows: V clear
        pha                     ; byte0
        lda T2,x
w2:     bvc w2
        clv
        ldx DATA                ; o2
        eor T3,x
        pha                     ; byte1
        lda #$0f
        .byte $cb, 0            ; sbx #0: X = o2 & $0F
        lda T4,x
w3:     bvc w3
        clv
        ldx DATA                ; o3
        eor T5,x
        pha                     ; byte2
        lda #$03
        .byte $cb, 0            ; sbx #0: X = o3 & $03
        lda T6,x
w4:     bvc w4
        ldy DATA                ; o4
        adc T7,y
        clv                     ; the ADC's overflow is not a byte-ready
        pha                     ; byte3
        tsx
        bne loop
; group 64: d255, the checksum, 0, 0. The first two only, into the code page.
x0:     bvc x0
        clv
        ldy DATA
        lda T0,y
x1:     bvc x1
        ldx DATA
        adc T1,x
        sta d255
        lda T2,x
x2:     bvc x2
        clv
        ldx DATA
        eor T3,x
        sta ck
        inc done
        jmp *
hdr:    .res 10
d255:   .byte 0
ck:     .byte 0
done:   .byte 0
end:
        .assert end - start <= 256, error, "rd.s: more than a page"
