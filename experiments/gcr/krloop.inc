; krloop.inc: kr's decode loop (kr.s says whose, and why each deviation), for zero page from $0080: kr.s
; and srv5.s include it after `.org $0080`. Needs KR_PAGE and the KR_ bases (kr_tabs.inc), `dataread`
; (the last group's exit) and the includer's entry to jump to `readdata` with V, C and SP set as kr.s's does.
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
zstart:
todataread:
        bne readcontd           ; bit rates %10..%00 come here every group (densty11sw is BVS): +4 cycles
        jmp dataread            ; Z: the last group (SP was 0)
readloop00:
        .byte $0c, $00, >KR_PAGE        ; nop abs: 4
readloop01:
        php                     ; 3
        plp                     ; 4
readloop10:
readloop11:
decode6:
        adc KR_PAGE,y           ; T6[o3&$0F] (+K6 in Y) + T7[o4] (in A), carry 0: byte3 of the last group
        pha
        lax DATA                ; o0 = 00000111
        eor #%11111000
        sax z:decode1 + 1         ; -----111: q1hi
        ora #%00000111
        tay                     ; (~q0)<<3 | 7
        ldx #%00111110
        php                     ; 7 of Krill's checksum cycles moved before o1's read: at %11 it came 3
        plp                     ; cycles after o1's byte-ready, and a disk 3% slow read o0 twice (VICE, 291 rpm)
        lda DATA                ; o1 = 11222223
        sax z:decode2 + 1         ; --22222-
        alr #%11000001          ; -11----- , C = q3hi
        tax
        lda KR_PAGE + KR_B0 - 7,y
decode1:
        eor KR_PAGE,x           ; T1[-11--111]
        tsx
        pha                     ; byte0
densty11sw:
        beq todataread          ; %11: BEQ; %10..%00: BVS (always taken: o1's byte-ready set V)
readcontd:
readdata:
        lda $00                 ; entry (3 cycles before the read, as his STA checksum)
        lda DATA                ; o2 = 33334444
        php                     ; the other 7 of his checksum's cycles, after o2's read: at %11 it came 2
        plp                     ; before the next byte-ready
        ldx #%00001111
        sax z:decode4 + 1         ; ----4444
        arr #%11110000          ; 33333--- (C in is q3hi)
        tay
decode2:
        lda $00                 ; T2[q2<<1]
        eor KR_PAGE + KR_B3,y   ; T3[q3<<3]
        pha                     ; byte1
        lda DATA                ; o3 = 45555566
        sax z:decode6 + 1         ; ----5566
        alr #%11111100          ; -455555-, C = 0
        tax
decode4:
        lda $00                 ; T4[q4hi]
        eor KR_B5,x             ; T5[-455555-]
        pha                     ; byte2
        ldy #KR_K6              ; before o4's read: o0's to o4's is then 104 cycles, four bytes at %11
        lax DATA                ; o4 = 66677777
        clv                     ; here, not last: o4's read proves its byte-ready is past, and o0's is 10+
        lda KR_PAGE + KR_B7,x   ; cycles off (Krill's ADC clears V last: at %11 3% fast, o0's edge lands on
                                ; it and the group runs 10 cycles late)
densityswt:
        bvs readloop11          ; %10..%00: BVC * (wait for o0's byte-ready)
bitrateswt:
        bvs readloop11          ; operand: the entry for the bit rate
        bvs readloop11
        bvs readloop11
        bvs readloop11
        bvs readloop11          ; two more than Krill's: at %11 the o0 edge sits at slot 3 at 300 rpm, so
        bvs readloop11          ; his chain had 4 cycles for a slow disk (3%) and 10 for a fast one
        jmp readloop11
zend:
