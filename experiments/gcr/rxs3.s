; rxs3: the C64 side of srv built with ATNL: the host clocks every bit pair with ATN (Krill's shape,
; fast2.md). ATN is flipped through DDRA with PRA bit 3 at 0: $3F drives it 0 (released), $37 makes
; it an input, the pull-up asserts it. Each pair is read 15 cycles or more after its flip (fast2.md
; step 2c: 14 is clean on the PAL clock with no measured margin, the NTSC clock needs 15): every read is
; indexed off X, which holds the next flip ($3F, $37), so it crosses a page and costs a cycle (Krill's
; NTSC build; the dummy read is $DC00). Bad lines, sprites and interrupts only slow it: no raster
; guard, no window. Per byte: lda/eor PORT, then
; lsr, lsr between reads; the junk bits (VIC bank, TXD, ATN's pin) fold into iob, and U2 = U relocated
; by it (U2[w ^ iob] = U[w]). Gaps into the flips follow the drive's preparation (srv.s) plus a cycle
; (step 2c: lateness can chain at 18-cycle spacing): 19 inside a byte, 22 into the second read, 24 into
; each loop pair's first byte (d253 .. d1), 29 into d255, 31 into the checksum (marked below).
; Receives nblk blocks of 258 bytes (sector, d254..d0, d255, checksum) as rxs2 does: block k into the
; page dest + k, 4 bytes at rec + 4k (sector, checksum, timer A high, timer B low). mode: bit 7 blanks
; the screen, bit 6 turns on 8 sprites (Y-expanded, side by side: the worst sprite DMA on 42 lines).
; Lab only: takes the machine, ends at jmp * with the bus released.
.include "rxtab.inc"
.include "wait.inc"
PORT = $dd00
DDRA = $dd02
REL  = $3f
ASR  = $37
DEST = $20
REC  = $1800

; one pair after the first: X the next flip, 15 cycles from the last flip to the read, 19 to the next
.macro pair fl
        lsr
        lsr
        ldx #fl
        nop
        nop
        eor PORT - fl, x
        stx DDRA
.endmacro

        .org $0900
start:  sei
        bit mode
        bpl nb
        lda $d011
        and #$ef
        sta $d011               ; DEN off: no bad lines from the next frame on
v1:     lda $d011
        bpl v1
nb:     bit mode
        bvc ns
        ldx #7
sp:     lda #$0d
        sta $07f8,x             ; data at $0340
        txa
        asl
        tay
        asl
        asl
        asl
        adc #40
        sta $d000,y             ; x 40 + 16 i
        lda #100
        sta $d001,y
        dex
        bpl sp
        lda #0
        sta $d010
        lda #$ff
        sta $d017
        sta $d015
ns:     lda #REL
        sta DDRA
        lda PORT
        and #$07
        sta base
        ora #$08                ; the reads after an assert see ATN's pin as 1
        lsr
        lsr
        eor base
        sta iob
        ldx #0
ur:     txa
        eor iob
        tay
        lda U,x
        sta U2,y
        inx
        bne ur
        lda base
        ora #$20
        sta PORT                ; DATA held: the drive starts
w0:     bit PORT                ; the drive is up when it holds CLK
        bvs w0
        ldy #0
dl:     nop                     ; and has seen DATA (its loop is 9 cycles)
        nop
        dey
        bne dl
        lda base
        sta PORT                ; every line released
        lda #$ff
        sta $dc04
        sta $dc05
        sta $dc06
        sta $dc07
        lda #$11
        sta $dc0e
        lda #$51
        sta $dc0f
        lda #0
        sta k
        lda #DEST
        sta pg
        jmp blk                 ; over the alignment
        .align 256
blk:    lda pg
        sta sa+2
        sta se+2
        sta sf+2
        tax
        dex
        stx sb+2                ; (pg-1):FF,y
        ldx #ASR
wr:     bit PORT                ; ready: CLK released
        bvc wr
.ifdef NOWAKE                   ; the control sweeps the quiet's length: jit x 5 cycles more, +53 a block,
        ldy jit                 ; so a block start meets a silenced drive's timeout path at every phase
jd:     dey                     ; of its T1 (not only where the drive's ready happens to put it)
        bne jd
        lda jit
        clc
        adc #53
        sta jit
.endif
        stx DDRA                ; the sector: F0
        ldx #REL
.ifdef NOWAKE                   ; the lab's negative control: the read at 15, as before the wake
        wait 8
.else
        ldy #15                 ; the wake (sil.s): a silenced drive may be in its timeout path,
dly:    dey                     ; blind for up to 65 drive cycles, so the first flip after quiet is
        bne dly                 ; read 85 cycles on (86 us PAL, 83 NTSC)
        nop
.endif
        lda PORT - REL, x       ;                                   85
        stx DDRA
        pair ASR
        pair REL
        pair ASR                ; d254: F0 (19; the drive's pla)
        tax
        lda U2,x
        sta secw
        ldx #REL
        lda PORT - REL, x       ;                                   17
        stx DDRA
        pair ASR
        pair REL
        lsr
        lsr
        ldx #ASR
        nop
        nop
        eor PORT - ASR, x
        ldy #254
        wait 3                  ; 24 into d253 (the drive's dey, bne)
lp:     stx DDRA                ; A (d253, d251 .. d1): F0
        tax
        lda U2,x
sa:     sta a:$0000,y           ; the previous byte (d254 .. d2) at buf + y
        ldx #REL
        lda PORT - REL, x       ;                                   18
        stx DDRA                ;                                   22
        pair ASR
        pair REL
        lsr
        lsr
        ldx #ASR
        nop
        nop
        eor PORT - ASR, x
        stx DDRA                ; B (d252 .. d0): F0 (19)
        tax
        lda U2,x
sb:     sta a:$00ff,y           ; A at buf - 1 + y
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        lsr
        lsr
        ldx #ASR
        dey
        nop
        eor PORT - ASR, x
        stx DDRA
        pair REL
        lsr
        lsr
        ldx #ASR
        nop
        nop
        eor PORT - ASR, x
        dey
        bne lp                  ; 24 into A's F0 (the drive's dey, bne)
lpe:    wait 6                  ; 29 into d255 (the drive's dey, bne, pla, jsr)
        stx DDRA                ; d255: F0
        tax
        lda U2,x
se:     sta a:$0000             ; d0
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        pair ASR
        pair REL
        lsr
        lsr
        ldx #ASR
        nop
        nop
        eor PORT - ASR, x
        wait 12                 ; 31 into the checksum (the drive's rts, lda abs, jsr: 20)
        stx DDRA                ; the checksum: F0
        tax
        lda U2,x
sf:     sta a:$00ff               ; d255
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        pair ASR
        pair REL
        lsr
        lsr
        ldx #ASR
        nop
        nop
        eor PORT - ASR, x
        stx DDRA                ; the ack: the drive goes busy
        tax
        lda U2,x
        sta ckw
        lda #REL                ; 16 after the ack
        sta DDRA
        lda k
        asl
        asl
        tax
t1:     lda $dc06
        ldy $dc05
        cmp $dc06
        bne t1
        sta REC+3,x
        tya
        sta REC+2,x
        lda ckw
        sta REC+1,x
        lda secw
        sta REC,x
        inc pg
        inc k
        lda k
        cmp nblk
        beq fin
        jmp blk
fin:    lda #0
        sta $dc0e
        sta $dc0f
        sta $d015
        lda $d011
        ora #$10
        sta $d011
        lda base
        sta PORT
        lda #REL
        sta DDRA
        inc done
        jmp *
.align 256
U:      rx_u
U2:     .res 256
base:   .byte 0
iob:    .byte 0
secw:   .byte 0
ckw:    .byte 0
k:      .byte 0
jit:    .byte 1
pg:     .byte 0
nblk:   .byte 0
mode:   .byte 0
done:   .byte 0
.assert REC >= done + 1 && REC + 4 * 21 <= DEST * 256, error, "rxs3: the records overlap"
.assert >lp = >lpe, error, "rxs3: the loop branch crosses a page"
