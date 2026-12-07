; quit5: srv5's QUIT without the DOS's power-on self-test (fast2.md, "Fixed cost (lane G)"). The host LOADs
; it to KR_PAGE (ld0 has the frame's fields by then) and jumps here. The head stays on srv5's track (CUR)
; or goes to PARK when past it (zone 1's last: the density the DOS's init sets), and one track more (in,
; out from PARK) when the stepper's phase there is 2: the init forces phase 0 ($F259), which holds the head
; where it is only on a phase-0 track. pk ($22 past the zero-page clear: the DOS and the next LOAD's srv5
; know the track without reading a header) is that track, or 0 (the DOS learns it) on an odd phase, a count
; off between tracks. First its own sums (fa's, over itself, against ck: ldtool's qsum writes them; srv5's
; LOAD checks only the frame), else the stock reset. Then the guard: the 146 ROM bytes the reset would run before $EB22 ($EAA0-$EB21, $FF10-$FF1F)
; must carry the stock 1541 ROMs' sums (325302-01+901229-05, 251968-03 and JiffyDOS 1541-II: the same
; bytes there), and $EB22 one of the two stock entries (A2 45 9A; 4C 49 FF with $FF49's SEI, LDX #$45, TXS,
; JMP $EB25); else the stock reset, jmp ($fffc). Past the guard, the reset's own state at $EAEA (SEI, CLD,
; $FF10's VIA 1 ports, zero page clear but $6F = 2, Y = 0), then $EAEA: the ROM's RAM test clears pages
; 1-7 (this code too) and falls into $EB22 with all of $0000-$07FF as the full reset leaves it (py65 on
; the three ROMs, test_gcr_write.Quit5). The zero-page and ROM checksum tests are what is skipped:
; about 0.9 s. Defines: SEEK and CUR (srv5's), PARK (the last track), GBAD (lab: a wrong sum, the guard
; must refuse).
PB   = $1800
VIA2 = $1c00
s1   = $00
s2   = $01
.ifndef PARK
PARK = 17
.endif
K1   = $34                      ; the sums (fa's order: $EB21 down to $EAA0, $FF1F down to $FF10)
.ifdef GBAD
K2   = $af ^ $01
.else
K2   = $af
.endif

        .org $0700
start:  lda #0                  ; its own sums first (ck, ldtool's qsum): a byte bent on the way is the
        sta s1                  ; stock reset, never this code acting on it
        sta s2
        tax
qk:     lda start,x
        jsr fa
        inx
        cpx #ck - start
        bne qk
        lda s1
        eor ck
        bne qn
        lda s2
        eor ck + 1
        beq qm
qn:     jmp ($fffc)
qm:     ldy CUR
        cpy #PARK + 1
        bcc q0
        ldy #PARK
q0:     sty pk
        jsr SEEK
        lda VIA2
        and #$03
        beq qp
        cmp #$02
        bne qo
        ldy pk                  ; phase 2: a track on (two half-steps), phase 0
        iny
        cpy #PARK + 1
        bcc q1
        dey
        dey
q1:     sty pk
        jsr SEEK
        jmp qp
qo:     lda #0                  ; odd
        sta pk
qp:
        lda #0
        sta s1
        sta s2
        ldx #$82                ; $EAA0-$EB21
qa:     lda $ea9f,x
        jsr fa
        dex
        bne qa
        ldx #16                 ; $FF10-$FF1F
qb:     lda $ff0f,x
        jsr fa
        dex
        bne qb
        lda s1
        cmp #K1
        bne qf
        lda s2
        cmp #K2
        bne qf
        lda $eb22
        cmp #$4c
        bne qs
        lda $eb23               ; 1541-II: JMP $FF49 and what it runs
        cmp #$49
        bne qf
        lda $eb24
        cmp #$ff
        bne qf
        ldx #7
qe:     lda $ff48,x
        cmp tb - 1,x
        bne qf
        dex
        bne qe
        beq go
qs:     ldx #3                  ; stock: LDX #$45, TXS
qc:     lda $eb21,x
        cmp tb,x
        bne qf
        dex
        bne qc
go:     sei
        cld
        txa                     ; X 0
qz:     sta $00,x
        inx
        bne qz
        lda pk
        sta $22                 ; the DOS's track for drive 0 (its init leaves it)
        dex
        stx $1803               ; $FF10's: VIA 1's port A out, DATA held, port B's directions
        lda #$02
        sta PB
        lda #$1a
        sta $1802
        lda #$02                ; the ZP test's count after the ROM's checksum
        sta $6f
        ldy #0
        jmp $eaea
fa:     clc
        adc s1
        sta s1
        clc
        adc s2
        sta s2
        rts
qf:     jmp ($fffc)
pk:     .byte 0
tb:     .byte $78, $a2, $45, $9a, $4c, $25, $eb ; $FF49-$FF4F (1541-II); $EB22-$EB24 stock: tb + 1..3
ck:     .res 2                  ; fa's s1, s2 over start..ck - 1 (ldtool's qsum)
end:
