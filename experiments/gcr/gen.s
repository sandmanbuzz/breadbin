; gen: build wr2's six encode tables on the drive from per-nibble parts. Runs in the stack page
; (before the frame ring arrives there), touches no zero page of its own (it writes TA there) and
; uses no stack: every variable is an instruction operand.
;
; With n = NIB[h], m = NIB[l] (five-bit codes) and c = n<<5 | m, each table entry is f(n) | g(m):
;   TA $00 = c>>2      = n<<3       | m>>2         U4 $0200 = c>>4  = n<<1  | m>>4
;   P $0300 = (c&3)<<6 | c>>8 = n>>3 | (m&3)<<6    Q $0400 = n>>1   | (m&15)<<4
;   L6 $0500 = (c&63)<<2 = (n&1)<<7 | m<<2         TH $0600 = c&255 = n<<5 | m
; The g parts are 16-byte tables, derived first from NIB (GTH); the f parts and the base h*16 of
; each store are patched into the inner loop once per high nibble. Upload: the code and NIB only;
; the derived parts go in page 7, scratch until the writer's code arrives there.
; In: nothing. Out: tables built, `fin` reached (jmp *). Clobbers A, X, Y, flags.
        .org $0100
start:  sei                     ; the DOS's IRQ would use the stack and run jobs in zero page
        ldx #15
gl:     lda GTH,x               ; m
        lsr
        lsr
        sta GTA,x               ; m>>2
        lsr
        lsr
        sta GU4,x               ; m>>4
        lda GTH,x
        asl
        asl
        sta GL6,x               ; m<<2
        asl
        asl
        sta GQ,x                ; m<<4 = (m&15)<<4
        asl
        asl
        sta GP,x                ; m<<6 = (m&3)<<6
        dex
        bpl gl
        ldy #15
oh:     lda GTH,y               ; n
        asl
        sta u4h+1               ; n<<1
        asl
        asl
        sta tah+1               ; n<<3
        asl
        asl
        sta thh+1               ; n<<5 (eight bits kept)
        lda GTH,y
        lsr
        sta qh+1                ; n>>1
        lsr
        lsr
        sta ph+1                ; n>>3
        lda GTH,y
        lsr                     ; C = n&1
        lda #0
        ror
        sta l6h+1               ; (n&1)<<7
        tya
        asl
        asl
        asl
        asl                     ; h*16: the row each store starts at
        sta tas+1
        sta u4s+1
        sta ps+1
        sta qs+1
        sta l6s+1
        sta ths+1
        ldx #15
il:
tah:    lda #0
        ora GTA,x
tas:    sta $00,x               ; zp,x
u4h:    lda #0
        ora GU4,x
u4s:    sta $0200,x
ph:     lda #0
        ora GP,x
ps:     sta $0300,x
qh:     lda #0
        ora GQ,x
qs:     sta $0400,x
l6h:    lda #0
        ora GL6,x
l6s:    sta $0500,x
thh:    lda #0
        ora GTH,x
ths:    sta $0600,x
        dex
        bpl il
        dey
        bpl oh
        inc gdone               ; for the lab (not uploaded: lives after `upload`)
fin:    jmp fin
GTH:    .byte $0a, $0b, $12, $13, $0e, $0f, $16, $17, $09, $19, $1a, $1b, $0d, $1d, $1e, $15  ; NIB
upload:
end:
GTA   = $0700
GU4   = $0710
GP    = $0720
GQ    = $0730
GL6   = $0740
gdone = $0750
.assert end - start <= 256, error, "gen must fit the stack page"
