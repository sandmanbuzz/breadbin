; snd: send what rd decoded to the C64, in fast.km's byte protocol (the host side is the kernel's
; jif_rx window), with rd's nibble permutation undone by the port tables: the wire carries true bytes.
;
; Order: d255 (rd's code page), then d254..d0 by PLA (rd leaves SP at 0, d254 at $0101), then the
; checksum. 257 bytes; the host stores them downwards. Runs in zero page (rd uses none), straight after
; rd with interrupts still off. Lab code: no ATN check, no timeouts.
;
; Per byte: the host holds DATA (busy); we prepare the four port values, release CLK (ready), wait for
; the host to release DATA (go), write the pairs at our cycles 6, 17, 27, 38 and CLK low (busy) at 49
; (src/mod/fast.s d_send: the same schedule; the cycles count from the PB read that sees go).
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

        .org $0010
start:  sei
        lda PB                  ; the device number jumpers read back in bits 5 and 6
        and #$60
        ora #$01
        sta exps                ; the port as we wait for go: host DATA low, nothing else
        lda #$08
        sta PB                  ; CLK low: busy
hold:   lda PB                  ; until the host holds DATA
        lsr
        bcc hold
        lda RD_D255
nx:     tay
        lsr
        lsr
        lsr
        lsr
        tax
        lda shi,x
        sta s2+1                ; bits 4, 5
        asl
        and #$0f
        sta s3+1                ; bits 6, 7
        tya
        and #$0f
        tax
        lda slo,x
        tax                     ; bits 0, 1
        asl
        and #$0f
        sta s1+1                ; bits 2, 3
        lda #0
        sta PB                  ; ready: CLK released
        lda exps
        nop                     ; (time for CLK to rise)
        nop
sw:     cmp PB                  ; go?                               cycle 0
        beq sw
        stx PB                  ;                                   6
s1:     lda #0
        wait 5
        sta PB                  ;                                   17
s2:     lda #0
        wait 4
        sta PB                  ;                                   27
s3:     lda #0
        wait 5
        sta PB                  ;                                   38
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
        lda RD_CK
        jmp nx
fin:    inc sdone
        jmp *
slo:    snd_lo
shi:    snd_hi
exps:   .byte 0
n:      .byte 0
ckd:    .byte 0
sdone:  .byte 0
end:
.assert end <= $0100, error, "snd: zero page only"
