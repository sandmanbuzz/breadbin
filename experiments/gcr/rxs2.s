; rxs2: the C64 side of srv built with PAIRS: two bytes a handshake (rxwin2.inc), otherwise rxs. Receives
; nblk blocks of 258 bytes (sector, d254..d0, d255, checksum) as 129 pairs, block k into the page at
; dest + k (d0 at offset 0). Per block,
; 4 bytes at rec + 4k: the sector, the checksum (both through U), then the time at its end: timer A's
; high byte and timer B's low byte (CIA 1; A runs from $FFFF, B counts A's underflows: the elapsed
; cycles are 65536 (255 - B) + 256 (255 - Ahi), to 256 cycles). blank: bit 7 blanks the screen.
; Lab only: takes the machine, ends at jmp * with the bus released.
.include "rxtab.inc"
.include "rxwin2.inc"
PORT = $dd00
DEST = $20                      ; first destination page
REC  = $1800

        .org $0900
start:  sei
        bit blank
        bpl nb
        lda $d011
        and #$ef
        sta $d011               ; DEN off: no bad lines from the next frame on
v1:     lda $d011
        bpl v1
nb:     lda PORT
        and #$07
        sta base
        tax                     ; X: every line released (go)
        lsr
        lsr
        eor base
        sta iob
        txa
        ora #$20
        tay                     ; Y: DATA held (busy)
        stx gox
        sty PORT
        sty busy
w0:     bit PORT                ; the drive is up when it holds CLK
        bvs w0
        lda #$ff
        sta $dc04
        sta $dc05
        sta $dc06
        sta $dc07
        lda #$11
        sta $dc0e               ; A: from $FFFF, continuous
        lda #$51
        sta $dc0f               ; B: counts A's underflows, loaded (after A's load: no stray underflow)
        lda #0
        sta k
        lda #DEST
        sta pg
blk:    lda pg              ; the stores' pages: the slot at pg:00,y, the first byte at (pg-1):FF,y
        sta s1a+2
        sta s2a+2
        sta s2b+2
        tax
        dex
        stx s1b+2
        ldy #0
        window2 s0a, dummy, s0b, secw   ; (sector, d254): the last block's checksum to dummy
        ldy #$fe
la:     window2 s1a, $0000, s1b, $00ff  ; (d253, d252) .. (d1, d0): d(y) and d(y-1)
        dey
        dey
        beq tail
        jmp la
tail:   window2 s2a, $0000, s2b, $00ff  ; (d255, checksum): d0 at 0, d255 at 255
        lda k
        asl
        asl
        tax
t1:     lda $dc06               ; B's low byte (its high byte unused: under 17 s)
        ldy $dc05
        cmp $dc06
        bne t1
        sta REC+3,x
        tya
        sta REC+2,x
        ldy prev
        lda U,y
        sta REC+1,x
        lda secw                ; through U already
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
        lda $d011
        ora #$10
        sta $d011
        lda gox
        sta PORT                ; leave the bus idle
        inc done
        jmp *
.align 256
U:      rx_u
prev:   .byte 0
base:   .byte 0
iob:    .byte 0
gox:    .byte 0
secw:   .byte 0
k:      .byte 0
pg:     .byte 0
busy:   .byte 0
dummy:  .byte 0
nblk:   .byte 0
blank:  .byte 0
done:   .byte 0
.assert REC >= done + 1 && REC + 4 * 21 <= DEST * 256, error, "rxs: the records overlap"
