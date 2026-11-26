; rdloop.inc: rd's decode loop, shared by rd.s and srv.s. Enter with the head past a header (the next
; sync is the data block's), V and the decode tables as rd.s describes. Leaves d0..d254 in the stack page
; (SP 0), d255 and the checksum (permuted) at the includer's d255 and ck. Clobbers A, X, Y.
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
