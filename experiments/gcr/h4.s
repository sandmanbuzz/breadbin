; h4: the C64 lab host for srv4 (fast2.md path step 4). Lab only: each entry takes the machine, does
; one thing, sets done and ends at jmp *; the test pokes the inputs and points the PC at the next.
;   pboot: hsup (boot.s holds DATA), then pstr.
;   pstr:  stream cnt bytes from ip to boot.s: one bit a CLK edge, DATA held = 1, LSB first, about 120
;          cycles a bit (boot.s reads DATA within 29 of the edge and needs about 75 at a byte's end).
;          Ends with CLK released (8 edges a byte) and DATA released. A JSR record must be the last.
;   pss:   session start: 4 ms released, CLK held, DATA held within 10 ms, CLK released, DATA released.
;   prd:   the command at cmdb (26 bytes), then nblk records (0: none, QUIT) as rxs3 receives them,
;          stopping after a record with sector 103 (the $FF record): block k into page DEST + k, 4
;          bytes at REC + 4k (sector, checksum, timer A high, timer B low); n the records received.
;   pex:   the exit signal: CLK and DATA held 50 ms.
; res: 0 done; 1 no up / no DATA held / no ready in about 7 s; 2 DATA not released.
.include "rxtab.inc"
.include "wait.inc"
PORT = $dd00
DDRA = $dd02
REL  = $3f
ASR  = $37
DEST = $20
REC  = $1800
ip   = $fb
CMDN = 26
FFSEC = 103                     ; rd_unperm($FF)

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
; the last read of a byte, 15 after its flip; X the next flip (ASR)
.macro last
        lsr
        lsr
        ldx #ASR
        nop
        nop
        eor PORT - ASR, x
.endmacro

        .org $0900
start:
setup:  sei
        lda PORT
        and #$07
        sta base
        sta PORT                ; every line released
        lda #REL
        sta DDRA
        lda #0
        sta res
        rts
okd:    lda #0
        .byte $2c
e2:     lda #2
        .byte $2c
e1:     lda #1
        sta res
dn:     lda base
        sta PORT
        lda #REL
        sta DDRA
        inc done
        jmp *

pboot:  jsr setup
        jsr hsup
        bcs e1
        bcc ps0
pstr:   jsr setup
ps0:    lda #0
        sta lvl
sb:     ldy #0
        lda (ip),y
        sta cur
        ldx #8
bt:     lda lvl
        eor #$10
        sta lvl
        lsr cur
        bcc b0
        ora #$20
b0:     ora base
        sta PORT                ; the edge, with the bit on DATA
        ldy #18
bd:     dey
        bne bd
        dex
        bne bt
        inc ip
        bne b1
        inc ip+1
b1:     lda cnt
        bne b2
        dec cnt+1
b2:     dec cnt
        lda cnt
        ora cnt+1
        bne sb
        jmp okd

pss:    jsr setup
        ldx #4
        jsr dms                 ; quiet: srv4 counts 64 polls (about 2 ms)
        lda base
        ora #$10
        sta PORT                ; CLK held
        ldx #0
        ldy #8
s1:     bit PORT
        bpl s2                  ; DATA held
        dex
        bne s1
        dey
        bne s1
        jmp e1
s2:     lda base
        sta PORT                ; CLK released
        ldx #0
        ldy #8
s3:     bit PORT
        bmi s4                  ; DATA released: in the session
        dex
        bne s3
        dey
        bne s3
        jmp e2
s4:     jmp okd

pex:    jsr setup
        lda base
        ora #$30
        sta PORT                ; CLK and DATA held
        ldx #50
        jsr dms
        jmp okd

dms:    ldy #198                ; X ms (about 5 x 198 + 8 cycles each)
dm1:    dey
        bne dm1
        dex
        bne dms
        rts

prd:    jsr setup
        lda base
        ora #$08                ; the reads after an assert see ATN's pin as 1
        lsr
        lsr
        eor base
        sta iob
        ldx #0
ur:     txa                     ; U2 = U relocated by iob (rxs3)
        eor iob
        tay
        lda U,x
        sta U2,y
        inx
        bne ur
        lda #ASR
        sta DDRA                ; the preamble
        ldy #30
pa:     dey
        bne pa
        lda #REL
        sta DDRA
        ldy #18
pb:     dey
        bne pb
        sta fl                  ; REL: the next flip is an assert
        ldx #0
cb:     lda cmdb,x
        sta cur
        lda #4
        sta c4
cf:     lda #0
        asl cur                 ; DATA: b7, b5, b3, b1
        bcc f0
        ora #$20
f0:     asl cur                 ; CLK: b6, b4, b2, b0
        bcc f1
        ora #$10
f1:     ora base
        sta PORT
        lda fl
        eor #REL ^ ASR
        sta fl
        sta DDRA                ; the flip
        ldy #18                 ; 90 or more to the next
fd:     dey
        bne fd
        dec c4
        bne cf
        inx
        cpx #CMDN
        bne cb
        lda base
        sta PORT                ; lines released
        ldy #40                 ; 200 before the ready poll: busy comes about 74 after the last flip
pw:     dey
        bne pw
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
        sta n
        lda #DEST
        sta pg
        lda nblk
        bne blk0
        jmp okd
blk0:   jmp blk
        .align 256
blk:    lda pg
        sta sa+2
        sta se+2
        sta sf+2
        lda #12
        sta wn
        ldx #0
        ldy #0
wr:     bit PORT                ; ready: CLK released (about 7 s at most)
        bvs go
        dex
        bne wr
        dey
        bne wr
        dec wn
        bne wr
        jmp e1
go:     ldx #ASR
        stx DDRA                ; the sector: F0
        ldx #REL
        ldy #15                 ; the wake (sil.s): read the first flip after quiet 85 on
dly:    dey
        bne dly
        nop
        lda PORT - REL, x       ;                                   85
        stx DDRA
        pair ASR
        pair REL
        last
        wait 5                  ; 24 into d254 (the drive's dey, bne, pla, tax, ora: 13)
        stx DDRA                ; d254: F0
        tax
        lda U2,x
        sta secw
        ldx #REL
        lda PORT - REL, x       ;                                   17
        stx DDRA
        pair ASR
        pair REL
        last
        ldy #254
        wait 3                  ; 24 into d253
lp:     stx DDRA                ; d253 .. d0: F0
        tax
        lda U2,x
sa:     sta a:$0000,y           ; the previous byte (d254 .. d1) at buf + y
        ldx #REL
        lda PORT - REL, x       ;                                   18
        stx DDRA                ;                                   22
        pair ASR
        pair REL
        last
        dey
        bne lp                  ; 24 into the next F0 (the drive's 13)
lpe:    wait 17                 ; 40 into d255 (the drive's dey, bne, tsx, bpl, lda, sta, ldy, bne, pla, tax, ora: 28)
        stx DDRA                ; d255: F0
        tax
        lda U2,x
se:     sta a:$0000             ; d0
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        pair ASR
        pair REL
        last
        wait 5                  ; 24 into the checksum (the drive's 13)
        stx DDRA                ; the checksum: F0
        tax
        lda U2,x
sf:     sta a:$00ff             ; d255
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        pair ASR
        pair REL
        last
        wait 4                  ; 23 into the ack (the drive's dey, bne, tsx, bpl, lda: 11)
        stx DDRA                ; the ack: the drive goes busy
        tax
        lda U2,x
        sta ckw
        lda #REL                ; 16 after the ack
        sta DDRA
        lda n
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
        inc n
        cmp #FFSEC
        beq fin
        lda n
        cmp nblk
        beq fin
        jmp blk
fin:    lda #0
        sta $dc0e
        sta $dc0f
        jmp okd
.assert >lp = >lpe, error, "h4: the loop branch crosses a page"
.assert >go = >dly, error, "h4: the wake's branch crosses a page"

        .include "hstart.inc"
.align 256
U:      rx_u
U2:     .res 256
base:   .byte 0
iob:    .byte 0
secw:   .byte 0
ckw:    .byte 0
cur:    .byte 0
lvl:    .byte 0
fl:     .byte 0
c4:     .byte 0
wn:     .byte 0
pg:     .byte 0
n:      .byte 0
nblk:   .byte 0
res:    .byte 0
done:   .byte 0
cnt:    .word 0
cmdb:   .res CMDN
.assert REC >= cmdb + CMDN && REC + 4 * 21 <= DEST * 256, error, "h4: the records overlap"
