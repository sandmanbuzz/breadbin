; sv.s: the SAVE (fast2-save-plan.md). Stored under I/O at SVB (hookins.s), copied onto UT1.. by hsv and run
; there, the KERNAL out, IRQs off, the caller's zero page and $FFFA-$FFFF set aside (hm9). Stage 2, the
; metadata path: every byte still goes through the DOS (raw IEC, no logical files: the caller's table is
; never touched). The DOS makes the entry and the first block (the ROM's own SAVE of a 0-byte body), we read
; the entry and the BAM back through a "#" buffer, plan the chain by the DOS's rule (d64lay.dos_next, K 10),
; write each block with U2, then the BAM and the entry's block count, and I0. Not for us (V, the original
; ISAVE, as if we had not been there): a wildcard in the name, an empty or backward range, one past $CFFF,
; one the caller's BASIC ROM hides, a drive that does not answer, an error when the DOS makes the entry.
.macro kcl t                    ; kcall (hookres.s), defined here first: X lost
        ldx #<t
        stx kj + 1
        ldx #>t
        stx kj + 2
        jsr kc
.endmacro
BAMC    = $ff00                 ; the BAM's track entries (18/0 bytes 4-143; BENCH's log, if any, lost)
SVK     = 10                    ; the DOS's interleave
svsrc:
        .org UT1
svo:    ldy #15                 ; no wildcard (the DOS's to refuse)
sg1:    lda pat,y
        cmp #'*'
        beq svp
        cmp #'?'
        beq svp
        dey
        bpl sg1
        lda $ae                 ; the length: more than none
        sec
        sbc $c1
        sta rml
        lda $af
        sbc $c2
        sta rmh
        bcc svp
        ora rml
        beq svp
        lda $ae                 ; the end at most $D000
        cmp #1
        lda $af
        sbc #$d0
        bcs svp
        lda hs01                ; the caller's BASIC ROM over $A000-$BFFF: the caller's bytes are not ours
        and #3
        cmp #3
        bne sg3
        lda $ae
        cmp #1
        lda $af
        sbc #$a0
        bcc sg3
        lda $c2
        cmp #$c0
        bcc svp
sg3:    lda rml                 ; blocks: (length + 2) / 254, up
        clc
        adc #2
        sta sv_tl
        lda rmh
        adc #0
        sta th
        lda #0
        sta nb
sg4:    inc nb
        lda sv_tl
        cmp #255
        lda th
        sbc #0
        bcc sg5
        lda sv_tl
        sbc #254
        sta sv_tl
        bcs sg4
        dec th
        bcc sg4
svp:    jmp hpass
sg5:    lda #0
        sta $90
        lda #$f1                ; the ROM's SAVE of nothing: OPEN 1, the name; the load address; CLOSE
        jsr lsa
        bit $90
        bmi svp                 ; no drive 8
        jsr knm
        lda #$61
        jsr lsa
        lda $c1
        jsr kout
        lda $c2
        jsr kout
        jsr kul
        lda #$e1
        jsr lsa
        jsr kul
        jsr rderr
        bne svp                 ; 63, 26, ...: the ROM's SAVE again, the same answer
        lda #$f2                ; OPEN 2: "#"
        jsr lsa
        lda #'#'
        jsr kout
        jsr kul
        lda #18                 ; the entry: the first closed PRG of this name, along the directory's links
        sta dt
        lda #1
        sta ds
        lda #19
        sta sv_tl
se1:    lda dt
        ldx ds
        jsr rdblk
        ldx #2
se2:    lda BUFP,x
        cmp #$82
        bne se4
        ldy #0
se3:    lda BUFP + 3,x
        cmp pat,y
        bne se4
        inx
        iny
        cpy #16
        bne se3
        txa
        sec
        sbc #16
        tax
        stx eo                  ; the entry's type byte
        lda BUFP + 1,x
        sta ct
        lda BUFP + 2,x
        sta cs
        jmp sb0
se4:    txa
        and #$e0
        clc
        adc #34
        tax
        bcc se2
        lda BUFP
        beq sfl
        sta dt
        lda BUFP + 1
        sta ds
        dec sv_tl
        bne se1
sfl:    jmp sfail
sb0:    lda #18                 ; the BAM's track entries
        ldx #0
        jsr rdblk
        ldx #139
sb1:    lda BUFP + 4,x
        sta BAMC,x
        dex
        cpx #$ff
        bne sb1
        lda #0                  ; free blocks off the directory track against the blocks after the first
        sta sv_tl
        sta th
        ldx #136
sb2:    cpx #68                 ; track 18
        beq sb3
        lda BAMC,x
        clc
        adc sv_tl
        sta sv_tl
        bcc sb3
        inc th
sb3:    dex
        dex
        dex
        dex
        cpx #252
        bne sb2
        lda th
        bne sw0
        ldx nb
        dex
        cpx sv_tl
        beq sw0
        bcs sfl
sw0:    lda $c1                 ; the blocks: link, (the load address,) the bytes
        sta src
        lda $c2
        sta src + 1
        lda #252
        sta pay
sw1:    lda rmh                 ; this block's bytes: min(pay, rm)
        bne sv_sw2
        lda rml
        cmp pay
        bcc sw3
        beq sw3
sv_sw2:    lda pay
        sta cnt0
        lda ct                  ; not the last: the next by the DOS's rule
        pha
        lda cs
        pha
        jsr anx
        lda ct
        sta l0w
        lda cs
        sta l1w
        pla
        sta cs
        pla
        sta ct
        jmp sw4
sw3:    sta cnt0                ; the last: link 0, the last byte's index
        ldx pay
        cpx #252
        bne sw3a
        clc
        adc #2
sw3a:   clc
        adc #1
        sta l1w
        lda #0
        sta l0w
sw4:    lda #0
        jsr bpos
        lda #$62
        jsr lsa
        lda l0w
        jsr kout
        lda l1w
        jsr kout
        lda pay
        cmp #252
        bne sw5
        lda $c1
        jsr kout
        lda $c2
        jsr kout
sw5:    ldy #0
sw6:    lda (src),y
        jsr kout
        iny
        cpy cnt0
        bne sw6
        jsr kul
        lda #'2'
        ldx ct
        ldy cs
        jsr ublk
        lda src                 ; on: src, rm
        clc
        adc cnt0
        sta src
        bcc sw7
        inc src + 1
sw7:    lda rml
        sec
        sbc cnt0
        sta rml
        bcs sw8
        dec rmh
sw8:    lda #254
        sta pay
        lda l0w
        beq sc0
        sta ct
        lda l1w
        sta cs
        jmp sw1
sc0:    lda #18                 ; the BAM: 18/0 read again (the buffer held the last block), its entries ours
        ldx #0
        jsr rdblk
        lda #4
        jsr bpos
        lda #$62
        jsr lsa
        ldy #0
sc1:    lda BAMC,y
        jsr kout
        iny
        cpy #140
        bne sc1
        jsr kul
        lda #'2'
        ldx #18
        ldy #0
        jsr ublk
        lda dt                  ; the entry's block count
        ldx ds
        jsr rdblk
        lda eo
        clc
        adc #28
        jsr bpos
        lda #$62
        jsr lsa
        lda nb
        jsr kout
        lda #0
        jsr kout
        jsr kul
        lda #'2'
        ldx dt
        ldy ds
        jsr ublk
        jsr scls
        ldx #si0 - svst          ; I0: the DOS's BAM from the disk
        jsr kss
        jsr kul
        jsr rderr
        lda #$61                ; as the ROM's SAVE leaves it
        sta $b9
        lda #0
        sta $90
        clc
        clv
        jmp hout
; sfail: the entry made but not ours to fill (not found, the disk too full): scratched, the ROM's SAVE again
sfail:  jsr scls
        ldx #svss - svst
        jsr kss
        jsr knm
        jsr rderr
        jmp hpass
scls:   lda #$e2                ; CLOSE 2
        jsr lsa
        jmp kul

; anx: the block after ct/cs, taken in BAMC (the DOS's rule: d64lay.Disk._next, dos_next)
anx:    ldx ct
        jsr ans                 ; ns, the entry's offset
        lda BAMC,y
        bne an3
        lda ct                  ; full: the next track away from 18, from the far end the other side
        cmp #18
        bcs an1
        dec ct
        bne anx
        lda #19
        bne an2
an1:    inc ct
        cmp #35
        bcc anx
        lda #17
an2:    sta ct
        lda #0
        sta cs
        beq anx
an3:    lda cs
        clc
        adc #SVK
        cmp ns
        bcc an5
        sbc ns
        beq an5
        sbc #1                  ; (C set)
an5:    sta cs
an6:    jsr abit
        and BAMC + 1,y
        bne an7
        inc cs
        lda cs
        cmp ns
        bcc an6
        lda #0
        sta cs
        beq an6
an7:    jsr abit
        eor #$ff
        and BAMC + 1,y
        sta BAMC + 1,y
        ldx ct
        jsr ans
        tya
        tax
        dec BAMC,x
        rts
; ans: X a track: ns its sectors, Y its BAMC offset
ans:    lda #21
        cpx #18
        bcc as1
        lda #19
        cpx #25
        bcc as1
        lda #18
        cpx #31
        bcc as1
        lda #17
as1:    sta ns
        dex
        txa
        asl
        asl
        tay
        rts
; abit: A cs's bit, Y its byte's offset in BAMC less 1
abit:   ldx ct
        jsr ans
        lda cs
        lsr
        lsr
        lsr
        sta sv_tl
        tya
        clc
        adc sv_tl
        tay
        lda cs
        and #7
        tax
        lda #1
ab1:    dex
        bmi ab2
        asl
        bne ab1
ab2:    rts

; rdblk: A/X track/sector into BUFP through buffer 2 (U1, B-P 0, 256 bytes)
rdblk:  tay
        lda #'1'
        jsr ublk2
        lda #0
        jsr bpos
        lda #8
        kcl TALK
        lda #$62
        kcl TKSA
        ldy #0
rb1:    sty sv_ky
        jsr acp
        ldy sv_ky
        sta BUFP,y
        iny
        bne rb1
        jmp unt
; ublk: A '1' or '2', X track, Y sector: "U<A> 2 0 X Y"
ublk:   sty cs0
        stx ct0
        jmp ub0
ublk2:  sty ct0
        stx cs0
ub0:    pha
        ldx #su - svst
        jsr kss
        pla
        jsr kout
        ldx #s20 - svst
        jsr kss2
        lda ct0
        jsr kdec
        lda #' '
        jsr kout
        lda cs0
        jsr kdec
        jmp kul
; bpos: "B-P 2 A"
bpos:   pha
        ldx #sbp - svst
        jsr kss
        pla
        jsr kdec
        jmp kul
; kss: LISTEN 8, SECOND 15, svst from X to the byte with bit 7 (kss2: no LISTEN); knm: the name, UNLSN
kss:    txa
        pha
        jsr lsn
        pla
        tax
kss2:   lda svst,x
        pha
        and #$7f
        jsr kout
        inx
        pla
        bpl kss2
        rts
knm:    ldy #0
kn1:    kcl gnm
        jsr kout
        iny
        cpy $b7
        bne kn1
        jmp unl
svst:
svss:    .byte "S", ':' | $80
si0:    .byte "I", '0' | $80
su:     .byte 'U' | $80
s20:    .byte " 2 0", ' ' | $80
sbp:    .byte "B-P 2", ' ' | $80
; kdec: A in decimal, no leading zeros
kdec:   sta dv
        lda #0
        sta dz
        lda #100
        jsr dg
        lda #10
        jsr dg
        lda dv
        ora #$30
        jmp kout
dg:     sta dd
        ldx #0
dg1:    lda dv
        cmp dd
        bcc dg2
        sbc dd
        sta dv
        inx
        bne dg1
dg2:    txa
        bne dg3
        bit dz
        bpl dg4
dg3:    ora #$30
        sec
        ror dz
        jmp kout
dg4:    rts
; rderr: the error channel; Z set: "00"
rderr:  lda #0                  ; EOI from what came before
        sta $90
        jsr ktalk
        jsr acp
        sta sv_e0
        jsr acp
        ora sv_e0
        eor #'0'
        sta sv_e0
sv_re1: bit $90
        bvs sv_re2
        jsr acp
        cmp #13
        bne sv_re1
sv_re2: jsr unt
        lda sv_e0
        rts
; lsn: LISTEN 8, SECOND 15; lsa: LISTEN 8, SECOND A; kout: CIOUT A (X, Y kept); kul: UNLSN
lsn:    lda #$6f
lsa:    pha
        lda #8
        kcl LISTEN
        pla
        kcl SECOND
        rts
kout:   stx sv_kx
        sty sv_ky
        jsr cio
        ldx sv_kx
        ldy sv_ky
        rts
kul     = unl
rml:    .byte 0                 ; the bytes left
rmh:    .byte 0
sv_tl:     .byte 0
th:     .byte 0
nb:     .byte 0                 ; the file's blocks
dt:     .byte 0                 ; the entry's directory block, its offset there
ds:     .byte 0
eo:     .byte 0
ct:     .byte 0                 ; this block
cs:     .byte 0
ns:     .byte 0
pay:    .byte 0                 ; this block's room for bytes (252 the first: the load address)
cnt0:   .byte 0                 ; this block's bytes
l0w:    .byte 0                 ; its link
l1w:    .byte 0
ct0:    .byte 0
cs0:    .byte 0
dv:     .byte 0
dd:     .byte 0
dz:     .byte 0
sv_e0:     .byte 0
sv_kx:     .byte 0
sv_ky:     .byte 0
svend:
SVN     = svend - svo
SVP     = (SVN + 255) / 256
SVB     = $e000 - SVP * 256
        .org svsrc + SVN
.assert svend <= BUFP, error, "sv: runs into BUFP"
