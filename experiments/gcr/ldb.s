; ldb.s: the first stage of the standalone loader (loader lane D; fast2.md, "First stage (lane D)"). A
; small PRG at $0801 (10 SYS2061) for a stock C64 KERNAL and a stock 1541: LOAD"LD",8,1 (or ,8) and RUN.
; It M-Ws a drive part to $0500 and M-Es it; the drive part reads LD2 (ld.s's PRG, unchanged) through
; the DOS's job queue, following its T/S chain, and sends each block over CLK and DATA, two bits at a
; time; the C64 part puts it at $0801 on, then jumps to LD2's entry (2061) as RUN would. LD2 boots srv5
; and loads the file as before. Built by ldboot.py, which writes ldbcfg.inc (T0/S0: LD2's first block).
;
; The wire is Michael Steil's fastboot1541 (github.com/mist64/fastboot1541, start.s; licence: "Do anything
; you want with it, but giving credit and emailing me about its use is very much appreciated"): the drive
; releases CLK (ready), the C64 releases DATA (go) at a raster line with no badline in reach, the drive
; puts four bit pairs on CLK and DATA 8 cycles apart, the C64 reads them 8 apart, holds DATA again, the
; drive holds CLK. Its nybble table, the VIC-bank EOR and both timed sequences are his, cycle for cycle.
; Added here: the chain walk (the DOS's read of the next T/S), one byte of each block's link ahead of its
; 254 data bytes (0: the last block), the return to the DOS, timeouts and the KERNAL's LOAD as fallback.
;
; Contracts: device 8 alone on the bus (the drive's ready test reads all of $1800, so the device number
; jumpers must read 0); screen on, YSCROLL 3 (the stock badline phase), no sprites; LD2's last block is
; stored whole (up to 252 bytes past its end are overwritten). The tape buffer ($0334 on) holds the
; receiver while LD2 arrives over $0801.
.setcpu "6502"
.include "ldbcfg.inc"           ; ldboot.py: T0, S0, LD2N (the name's length)
SETLFS = $ffba
SETNAM = $ffbd
OPEN   = $ffc0
CHKOUT = $ffc9
CLRCHN = $ffcc
CHROUT = $ffd2
LOAD   = $ffd5
CLALL  = $ffe7
RCV    = $0334                  ; the receiver's home: the tape buffer
LDE    = 2061                   ; LD2's entry (ld.s's SYS address)
to     = $fb                    ; rb's timeout (high byte)
fl     = $fc                    ; the block's link track: 0 on the last block

        .org $07ff
        .word $0801
        .word bl1, 10
        .byte $9e, "2061", 0
bl1:    .word 0
.assert * = 2061, error, "ldb: the SYS address"
        lda $02a6               ; the KERNAL's PAL flag: 0 on NTSC
        bne pal
        lda #$ea                ; NTSC: the first read 15 cycles after the go, not 14 (see rb)
        sta rcvi + (rbd - RCV)
        sta rcvi + (rbd - RCV) + 1
pal:    ldx #RCVN
cp:     lda rcvi - 1,x
        sta RCV - 1,x
        dex
        bne cp
        lda #15
        tay
        ldx #8
        jsr SETLFS
        lda #0
        jsr SETNAM
        jsr OPEN                ; 15,8,15: no bus traffic without a name
        ldy #0                  ; M-W 32 bytes at a time
mw:     jsr cko
        ldx #0
m1:     lda mwc,x
        jsr CHROUT
        inx
        cpx #6
        bne m1
m2:     lda drvi,y
        jsr CHROUT
        iny
        tya
        and #31
        bne m2
        jsr CLRCHN              ; UNLISTEN: the drive runs the M-W
        clc
        lda mwc + 3
        adc #32
        sta mwc + 3
        cpy #(DRVN + 31) & $e0
        bcc mw
        jsr cko
        ldx #0
e1:     lda mec,x
        jsr CHROUT
        inx
        cpx #5
        bne e1
        jsr CLRCHN              ; the M-E runs after this UNLISTEN; no ATN from here to the end
        jmp RCV
cko:    ldx #15
        jmp CHKOUT
mwc:    .byte "M-W", <DRV, >DRV, 32
mec:    .byte "M-E", <DRV, >DRV

; ---- the receiver, copied to RCV ----
rcvi:
        .org RCV
rcv:    sei
        lda $dd00
        pha                     ; the KERNAL's port value, back at the end
        lda #$23                ; DATA held: not ready (VIC bank 0: bits 0, 1 must read 1, see the EOR)
        sta $dd00
        ldx #0
        stx to
w0:     bit $dd00
        bvc blk                 ; CLK held: the drive part runs
        dex
        bne w0
        dec to
        bne w0                  ; about 0.7 s
        beq tmo
blk:    jsr rb                  ; the link track first
        sta fl
        ldy #0
bl:     jsr rb
ds:     sta $07ff,y             ; block 0 starts with LD2's load address
        iny
        cpy #254
        bne bl
        tya
        clc
        adc ds + 1
        sta ds + 1
        bcc b2
        inc ds + 2
b2:     lda fl
        bne blk
        sta $0800               ; 0 again (the load address's high byte went there)
        pla
        sta $dd00
        cli
        jsr CLALL               ; lfn 15 out of the KERNAL's table (LD2 opens it again)
        jmp LDE
tmo:    pla                     ; no drive part, or it stopped: the KERNAL's LOAD of LD2
        sta $dd00
        cli
        jsr CLALL
        lda #1
        ldx #8
        ldy #1
        jsr SETLFS
        lda #LD2N
        ldx #<nm
        ldy #>nm
        jsr SETNAM
        lda #0
        jsr LOAD
        bcs rdy
        jmp LDE
rdy:    lda #0                  ; NEW: what is at $0801 is a part of LD2
        sta $0801
        sta $0802
        jmp ($a002)
; rb: one byte (fastboot1541's receive). Waits for the drive's ready (CLK released), about 0.85 s at
; most (then tmo, rb's return dropped); X destroyed, Y kept.
rb:     ldx #0
        stx to
r0:     bit $dd00
        bvs r1
        dex
        bne r0
        dec to
        bne r0
        pla
        pla
        jmp tmo
r1:     lda $d012               ; no badline within the byte: not on a line 2 mod 8 at 50 and on
        cmp #50
        bcc r2
        and #7
        cmp #2
        beq r1
r2:     lda #$03                ; DATA released: go
        sta $dd00
        pha                     ; 3
        pla                     ; 4
rbd:    bit $00                 ; 3; NOP NOP (4) on NTSC: the C64's 8 cycles are 7.82 us there against the
                                ; drive's 8, and the drive's first write comes 7..14 us after the go (its
                                ; 7-cycle poll), so the reads must start in 14..15 us (PAL 14 cycles 14.21,
                                ; NTSC 15 cycles 14.67; under VICE 14 on NTSC read one pair early)
        lda $dd00               ; bits 7, 6
        lsr
        lsr
        eor $dd00
        lsr
        lsr
        eor $dd00
        lsr
        lsr
        eor $dd00
        ldx #$23                ; DATA held: not ready
        stx $dd00
        rts
nm:     .byte LD2NAME
rend:
RCVN    = rend - RCV
.assert RCVN < 256, error, "ldb: the receiver's copy loop"
.assert rend <= $03fc, error, "ldb: the receiver past the tape buffer ($03FC: the test's flag)"
        .org rcvi + RCVN

; ---- the drive part, M-W'd to DRV ----
drvi:
DRV     = $0500
        .org DRV
        lda #$08
        sta $1800               ; CLK held: running
        lda #T0
        ldx #S0
nb:     sta $06                 ; buffer 0's job: the T/S
        stx $07
        lda #0
        sta $f9                 ; the buffer $D586 reads into: 0 ($0300)
        cli
        jsr $d586               ; the DOS's read (job $80), retries and all
        sei
        ldx #0                  ; the bytes 0, 2, 3, .. 255: the link track, then the data
sl:     stx ix
        lda $0300,x
        eor #3                  ; fastboot1541 from here: the receiver's VIC bank bits
        pha
        lsr
        lsr
        lsr
        lsr
        tax
        ldy enc,x
        ldx #0
        stx $1800               ; ready: lines released
        pla
        and #$0f
        tax
        lda enc,x
wc:     ldx $1800
        bne wc                  ; the C64 released DATA
        sta $1800
        asl
        and #$0f
        sta $1800
        tya
        nop
        sta $1800
        asl
        and #$0f
        sta $1800
        jsr $e9ae               ; CLK held 10 cycles later
        ldx ix
        inx
        beq dn
        cpx #1
        bne sl
        inx                     ; byte 1 (the link sector) is not sent
        bne sl
dn:     ldx $0301
        lda $0300
        bne nb
        sta $1800               ; the last block: lines released, back to the DOS
        cli
        rts
enc:    .byte %1111, %0111, %1101, %0101, %1011, %0011, %1001, %0001
        .byte %1110, %0110, %1100, %0100, %1010, %0010, %1000, %0000
ix:     .byte 0
dend:
DRVN    = dend - DRV
.assert DRVN <= 256, error, "ldb: the drive part"
