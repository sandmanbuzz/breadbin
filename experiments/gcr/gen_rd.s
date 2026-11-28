; gen_rd: build rd's eight decode tables ($0300-$078E) on the drive. Runs in the stack page, before
; rd fills it; zero page is its scratch (rd uses none).
;
; Every entry is H[n] + V at base + X + Y[n], n over the 16 nibble codes (gen_tabs.rd_gen):
;   Y  shifts of the codes (n, n<<1..n<<4, n>>1, zeros), built here into zero page $00-$6F;
;   H  16-byte tables (NIB, SIG<<4, TAU, H3, H4) uploaded at RD_GEN_H, zeros built after them;
;   JOBS per table: count, base lo, base hi, Y's zero-page address, H's low byte; count pairs X, V
;        (uploaded into zero page at JOBS, after the Y tables and the variables).
; Only valid entries are written: the packed tables overlap in each other's holes.
; In: JOBS and the H block uploaded. Out: tables built, `fin` reached. Clobbers A, X, Y, ZP.
; Lab entry only: the debugger pokes and starts it. Under a live DOS the upload itself is unsafe (the
; DOS's stack is in this page and its buffer pointers in zero page): a kernel path needs a bootstrap in
; a DOS buffer that takes the drive first (docs/design/fast2.md).
.include "rdgen.inc"
ptr  = $70
cnt  = $72
xs   = $73
HPG  = RD_GEN_H & $ff00
.assert JOBS >= xs + 1, error, "gen_rd: the jobs overlap ptr/cnt/xs"

        .org $0100
start:  sei                     ; the DOS's IRQ would push into this page and run jobs from zero page
        cld
        ldx #15
sh:     lda RD_GEN_H,x          ; NIB
        sta Y_n,x
        lsr
        sta Y_nr1,x
        lda RD_GEN_H,x
        asl
        sta Y_n1,x
        asl
        sta Y_n2,x
        asl
        sta Y_n3,x
        asl
        sta Y_n4,x
        lda #0
        sta Y_z,x
        sta RD_GEN_H+80,x       ; H's zero table
        dex
        bpl sh
        ldx #0
tbl:    lda JOBS,x              ; count (0: done)
        beq fin
        sta cnt
        lda JOBS+3,x
        sta yld+1
        lda JOBS+4,x
        sta hld+1
        lda JOBS+1,x
        sta blo+1
        lda JOBS+2,x
        sta bhi+1
        inx
        inx
        inx
        inx
        inx
pair:   lda JOBS,x              ; ptr = base + X
        clc
blo:    adc #0
        sta ptr
bhi:    lda #0
        adc #0
        sta ptr+1
        lda JOBS+1,x
        sta vv+1
        inx
        inx
        stx xs
        ldx #15
nl:
yld:    ldy $00,x
hld:    lda HPG,x
        clc
vv:     adc #0
        sta (ptr),y
        dex
        bpl nl
        ldx xs
        dec cnt
        bne pair
        beq tbl
.ifdef BOOT
fin:    rts                     ; JSR'd by boot.s
.else
fin:    inc gdone               ; for the lab
        jmp *
.endif
gdone:  .byte 0
end:
.assert end - start <= 256, error, "gen_rd must fit the stack page"
.ifdef BOOT
.assert end <= $0180, error, "gen_rd: runs into boot.s's body (BODY)"
.endif
