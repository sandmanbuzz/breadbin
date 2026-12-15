; srv81: srv5's wire on a 1581 (fast2.md, plan item 1581). The host is h4 -D W2 -D KRS as for srv5, unchanged:
; the session states, the command by the ATN up-link (26 bytes: op, trk, -, nwant, want[21], check), the
; records (s, d254 .. d0, d255, ck, hk; then busy on the host's next release). What differs is the drive:
;   - Reads by the ROM's job (READ $80, buffer 8 at $0B00, STROBE_CONTROLLER $FF54: php, cli, brk, wait, plp),
;     the controller's track cache under it: one revolution a track, then every sector from RAM. Sectors
;     are logical (256 bytes, 0-39), tracks 1-80; want holds them raw (no rd_perm: the drive has no GCR).
;     One job per side per command (its status, the side into the cache); the side's other sectors are
;     sent from the cache page the ROM's hit would copy (a hit has no status of its own), and the send
;     folds each byte into ck while it waits on the host: about 5 ms a block of job and checksum saved.
;   - The 1581's ATN acknowledge is an enable (CIA port B bit 4, pulls DATA while ATN is asserted), not the
;     1541's XOR: srv5's ATNA writes become plain line states, bit 4 is always 0, and so is bit 5 (the fast
;     serial direction: 1 would drive DATA from the CIA's shift register).
;   - The send's port values come from LO/HI (tabs81 in test_gcr_write.py, loaded with the code): rd_perm(x)'s pulled
;     lines per flip, as srv5's code puts them (release: DATA b1, CLK b3; assert: b0, b2; release: b5, b4;
;     assert: not b7, b6), so h4's U decodes them unchanged. The first flip's pair in bits 1/3, the
;     second's in bits 0/2 (asl, and #$0F); bits 0 and 2 are inputs.
;   - The CIA's FLAG interrupt (ATN) is disabled at start: the jobs run under the ROM's IRQ, which would
;     otherwise take an ATN edge. QUIT resets the drive, which restores it.
;   - 2 MHz: the up-link samples 14 us after the drive sees a flip (srv5's 12 + UD at 1 MHz), and every poll
;     loop with a timeout is padded to srv5's period, so the session timeouts are the same in real time.
.setcpu "6502"
.include "wait.inc"
; wj n: wait.inc's wait in fewer bytes for the delays this file uses (same cycles; flags kept): d22 is 22 cycles with its jsr
.macro wj n
        .if (n) = 22
        jsr d22
        .elseif (n) = 50
        jsr d22
        jsr d22
        nop
        nop
        nop
        .elseif (n) = 15
        php
        plp
        nop
        nop
        nop
        nop
        .elseif (n) = 13
        php
        plp
        nop
        nop
        nop
        .else
        wait n
        .endif
.endmacro
.ifndef UW
UW = 22                         ; 2 + UW + 4 cycles from the flip seen to the sample: 14 us
.endif
PB    = $4001
ICR   = $400d
JOBST = $0a                     ; buffer 8's job code and status
JOBT  = $1b                     ; buffer 8's track, sector
JOBS  = $1c
DSTATE = $26                    ; the DOS's drive (motor) state
DIRTY = $87                     ; b7: the track cache holds writes the disk lacks
CTRK  = $1f                     ; the cached track, 0-based
CACHE = $8c                     ; the track cache's page: a side's sector s at CACHE + s mod 20 ($CF64)
STROBE = $ff54
LO    = $0900                   ; the send tables (tabs81)
HI    = $0a00
BLK   = $0b00
SEED  = $a5
FFSEC = 103                     ; rd_unperm($FF): srv5's $FF record's sector as the host decodes it
CMDN  = 26
WANT_MAX = 21

        .org $0300
start:  sei
        cld
        tsx                     ; the DOS's stack, kept: its buffer table is at $01F1-$01F9, the page's top
        stx sp0
        lda #$10
        sta ICR                 ; FLAG (ATN) interrupt off
        lda #0
        sta PB                  ; lines released, ATNA and fast serial off
        sta ck
        jsr gen
        lda DIRTY               ; the track cache dirty (b7): written back by the controller before it
        bpl s1                  ; leaves the track, but not by a reset (QUIT, the C64's): TRKWRT it now
        ldx CTRK
        inx
        stx JOBT
        lda #$a2
        jsr job
s1:     jmp out

.ifdef BURST
; the send as a burst (srv5 RES's wire, h4 BST's receive): the block d255, d254 .. d0 in two passes of 128 bytes, then
; secp, ck, hk and a spare (tb), 64 cycles a byte at 2 MHz: four port writes 16 cycles apart (8 us, as the 1541's),
; no handshake. Each pass starts on the host's ATN edges (T0, +10, +18, +26 us, srv5's g0 at twice the clock: three
; samples halve the 3.5 us poll jitter to under 0.4 us). ck is folded before the ready (the host's time). X counts
; the pass, the pass's operand (sl, lm: lo, limit) is set by the glue.
tb    = VARS + 2                ; spare, hk, ck, secp: the tail pass reads them upward
ps    = t
send:   sta sl + 2
        sta sl2 + 2
        sta pp + 2
        sta lb + 2
        lda ck
        ldx #0
pp:     eor BLK,x
        inx
        bne pp
        sta ck
        stx ps
        stx lm + 1
        stx PB                  ; ready
        ldx #127
        stx sl + 1
        stx sl2 + 1
lb:     ldy BLK + 255
        lda LO,y
        ldx #128
g0:     bit PB                  ; T0
        bpl g0
        nop
        nop
        nop
        nop
        nop
        bit PB
        bpl a1
        nop
        nop
a1:     nop
        nop
        nop
        nop
        bit PB
        bmi a2
        bit $00
a2:     nop
        nop
        nop
        nop
        bit PB
        bpl a3
        nop
a3:     nop
        nop
        nop
        nop
        nop
        nop
        bit $00                 ; the first write 74.4 cycles after T0 (srv5's 37.4 us)
lp:     sta PB
        asl
        and #$0f
        dex
        nop
        nop
        nop
        sta PB
        lda HI,y
sl:     ldy BLK,x
        nop
        nop
        sta PB
        asl
        and #$0f
        nop
        nop
        nop
        nop
        sta PB
        lda LO,y
        nop
        nop
        nop
        nop
        sta PB
        asl
        and #$0f
        dex
        nop
        nop
        nop
        sta PB
        lda HI,y
sl2:    ldy BLK,x
        nop
        nop
        sta PB
        asl
        and #$0f
        nop
        nop
        nop
        nop
        sta PB
        lda LO,y
        nop
        nop
        nop
        nop
lm:     cpx #0
        bne lp
        ldx ps
        bne s23
        inc ps
        ldx #127
        lda #0
        sta sl + 1
        sta sl2 + 1
        lda #$ff
        sta lm + 1
        bne s9                  ; always
s23:    dex
        bne sdn
        inc ps
        ldy secp
        ldx #3
        lda #<tb
        sta sl + 1
        sta sl2 + 1
        lda #>tb
        sta sl + 2
        sta sl2 + 2
s9:     lda LO,y
        jmp g0
sdn:    lda #$08
        sta PB                  ; busy
        rts
.assert >lp = >(lm + 3), error, "srv81: the burst loop must not cross a page"
.else

; the send: one record. Ready (CLK released), the wake (an assert), then per byte four flips.
send:   sta sl + 2              ; A: the block's page; ck folds in its bytes
        sta lb + 2
        dec sl + 2              ; sl reads page - 1 + 255 + x
        lda #0
        sta PB
g0:     bit PB
        bpl g0
        lda secp
        jsr sb
        ldx #255
sl:     ldy BLK - 1,x           ; d254 .. d0
        tya
        eor ck
        sta ck                  ; in the host's time: the drive waits on it below anyway
        lda LO,y
q1:     bit PB
        bmi q1
        sta PB
        asl
        and #$0f
q2:     bit PB
        bpl q2
        sta PB
        lda HI,y
q3:     bit PB
        bmi q3
        sta PB
        asl
        and #$0f
q4:     bit PB
        bpl q4
        sta PB
        dex
        bne sl
lb:     lda BLK + 255
        tay
        eor ck
        sta ck
        tya
        jsr sb
        lda ck
        jsr sb
        lda hk
        jsr sb
q5:     bit PB
        bmi q5                  ; the host's next release: busy
        lda #$08
        sta PB
        rts
sb:     tay
        lda LO,y
r1:     bit PB
        bmi r1
        sta PB
        asl
        and #$0f
r2:     bit PB
        bpl r2
        sta PB
        lda HI,y
r3:     bit PB
        bmi r3
        sta PB
        asl
        and #$0f
r4:     bit PB
        bpl r4
        sta PB
        rts

.endif
; rcv (W2): CMDN bytes to cmdb, 4 flips a byte, (DATA, CLK) pairs, n1 from the first two, n2 the last two
rcv:    ldy #<-CMDN
f1:     bit PB
        bpl f1                  ; asserted
        wj UW
        lda PB
        and #$05
        sta t
f2:     bit PB
        bmi f2
        wj UW
        lda PB
        and #$05
        asl
        ora t
        tax                     ; n1
f3:     bit PB
        bpl f3
        wj UW
        lda PB
        and #$05
        sta t
f4:     bit PB
        bmi f4
        wj UW
        lda PB
        and #$05
        asl
        ora t
        ora hi,x
        sta cmdb + CMDN - 256,y
        iny
        bne f1
        rts

; a command: ATN asserted (the preamble); its release, 26 bytes, busy, the check
cmd:
c0:     bit PB
        bmi c0
        jsr rcv
        lda #$08
        sta PB                  ; busy, before the host polls
        ldx #CMDN - 1
        lda #SEED
cx:     eor cmdb,x
        dex
        bpl cx
        tay
        bne bad
        lda op
        bne c3
        jmp q0
c3:     lsr
        bcc bad                 ; write: not yet
        .ifdef BURST
        beq bad                 ; READ: the lab's (the hook loads by name)
        .else
        beq rd
        .endif
        cmp #1
        bne bad
        jmp ld3                 ; op 3: LOAD, the name in want (nwant 1-16)
        .ifndef BURST
rd:     ldy nwant               ; READ: nwant 1-21, trk 1-80
        dey
        cpy #WANT_MAX
        bcs bad
        ldy trk
        dey
        cpy #80
        bcs bad
        ldx #0
        stx ix
        dex
        stx side                ; no side cached: each command's first sector of a side is a job
rl:     ldx ix
        lda want,x
        sta secp
        cmp #40
        bcs nos                 ; the ROM's READ takes any sector: 40 up would come back OK
        ldx #0
        cmp #20
        bcc r0
        sbc #20
        inx                     ; X: the side (sectors 20-39: 1), A: the sector on it
r0:     cpx side
        bne rj
        clc
        adc CACHE               ; the side's in the cache: its page there, as the ROM's hit copies it
        bne rs                  ; always
rj:     stx side
        lda secp
        sta JOBS
        lda trk
        sta JOBT
        lda #$80                ; READ: a hit copies from the cache, a miss reads the side into it
        jsr job
        bne terr
        lda #>BLK
rs:     ldx #0
        stx ck                  ; the send folds the block into it
        stx hk                  ; a hit's status is the job's: OK
        jsr send
        inc ix
        dec nwant
        bne rl
        jmp idle
        .endif
bad:    lda #0                  ; a bad command: ck 0, hk 0
        sta hk
        beq cz                  ; always
nos:    lda #$02                ; hk: the 1581's header-not-found
terr:   sta hk                  ; the job's status
        lda trk                 ; a sector the track lacks: the $FF record, ck the track
cz:     ldx #0                  ; ck, BLK's XOR undone: the send folds it back in
cs:     eor BLK,x
        inx
        bne cs
        sta ck
        lda #FFSEC
        sta secp
        lda #>BLK
        jsr send
        jmp idle
; op 3, LOAD: the name (nwant 1-16 bytes of want, exact: the host takes the ROM's LOAD for a pattern) in the
; directory (40/3 and its links), a closed PRG; then its chain, every block as a record (its links are in it:
; the host stops at the one whose track is 0), at most 255; then the $FF record (hk 0, or the job's status; a
; name not found or a broken chain: hk 2, the 1581's header-not-found)
ldb:    jmp bad
ldt:    jmp terr
ld3:    ldy nwant
        beq ldb
        cpy #17
        bcs ldb
        lda #40
        sta ctk
        sta ltk
        lda #3
        sta ds
        lda #$ff
        sta side
ld4:    lda ds
        jsr getb
        bcs ldt
        sta dp1 + 2
        sta dp2 + 2
        sta dp3 + 2
        sta dp4 + 2
        sta dp7 + 2
        ldx #0
        stx off
ld5:    ldy off
dp1:    lda $ff02,y
        and #$8f
        cmp #$82                ; a closed PRG
        bne ld8
        tya
        clc
        adc #5
        tay
        ldx #0
ld6:    cpx nwant
        bcs ld7
dp3:    lda $ff00,y
        cmp want,x
        bne ld8
        inx
        iny
        bne ld6                 ; always (the entry's name is in the block)
ld7:    cpx #16                 ; the name's rest is padding
        bcs ld9
dp4:    lda $ff00,y
        cmp #$a0
        bne ld8
        inx
        iny
        bne ld7                 ; always
ld8:    lda off
        clc
        adc #32
        sta off
        bne ld5
dp2:    lda $ff00               ; the block's link: the next directory block, or the end (track 0)
        beq ldn
        sta ctk
dp7:    lda $ff01
        sta ds
        bne ld4                 ; (track 0 is the end; a link to sector 0 is no directory)
ldn:    lda #2                  ; not found
        jmp terr
ld9:    ldy off                 ; the first block of the file: its T/S
        lda dp1 + 2
        sta dp5 + 2
        sta dp6 + 2
dp5:    lda $ff03,y
        sta nt
dp6:    lda $ff04,y
        sta ns
        lda #$ff
        sta ltk                 ; the chain's first track is not the directory's (40): the cache is no help
        sta side
        lda #2
        sta nc                  ; (counts up from 2: the wrap is the 254th block)
lc:     lda nt
        beq ldn                 ; the chain ends before a block (a file of no blocks)
        cmp #81
        bcs ldn
        sta ctk
        cmp ltk
        beq lc1
        sta ltk
        ldx #$ff
        stx side                ; a new track: the cache is another track's
lc1:    lda ns
        jsr getb
        bcc lc2
        jmp terr
lc2:
        sta lp1 + 2
        sta lp2 + 2
        ldy #0
lp1:    lda $ff00,y
        sta nt
        iny
lp2:    lda $ff00,y
        sta ns
        lda lp1 + 2
        ldx #0
        stx ck
        stx hk
        jsr send                ; (secp: the sector, getb)
        lda nt
        beq lde                 ; the last block
        inc nc
        bne lc                  ; 254 blocks at most, the $FF record the 255th (a longer chain: no end, the host takes the ROM's LOAD)
lde:    lda #0
        sta hk
        jmp cz                  ; the $FF record, ck 0, hk 0

; getb: sector A of track ctk (A 0-39): carry clear, A the block's page (the track cache's after a hit, BLK after
; a job); carry set, A the status (the 1581's header-not-found for a sector 40 up: the ROM's READ would not
; refuse it). The cache is the side's: side the one cached (ltk's), $ff none
getb:   sta secp
        cmp #40
        bcs gb9
        ldx #0
        cmp #20
        bcc gb0
        sbc #20
        inx                     ; X: the side, A: the sector on it
gb0:    cpx side
        bne gb1
        clc
        adc CACHE               ; a hit: the page the ROM's hit would copy from
        clc
        rts
gb1:    stx side
        lda secp
        sta JOBS
        lda ctk
        sta JOBT
        lda #$80
        jsr job
        bne gb8
        lda #>BLK
        clc
        rts
gb9:    lda #2
gb8:    sec
        rts

moff:   lda #$8a                ; motor off; the DOS's drive state too (MOTOFFI leaves it: the next READ
        jsr job                 ; would skip the spin-up and wait on the 1770 forever). Returns A = 0
        lda #0
        sta DSTATE
        rts
job:    ldx #8                  ; A: the job code, for buffer 8; returns its status, Z on OK
        jsr STROBE
        lda JOBST
        rts

; the session (srv5's states; loops padded to its periods)
iex:    ldx #9                  ; CLK and DATA held: 9 x 256 polls of 15 us, about 35 ms
ie1:    lda PB
        and #$85
        cmp #$05
        bne ix1
        wj 15
        dey
        bne ie1
        dex
        bne ie1
        jmp out
ix1:    jmp idle
out:    jsr moff
        sta PB
o0:     ldx #64
o1:     lda PB
        and #$85
        beq oq                  ; quiet
        cmp #$04                ; CLK alone, after a quiet bus?
        bne o0
        txa
        bne o0
os:     ldy #16                 ; idle comes here too: a session start in a session is the host's
oc:     lda PB
        and #$85
        cmp #$04
        bne out
        dey
        bne oc
        lda #$02
        sta PB                  ; DATA held: seen (Y is 0)
ow:     lda PB
        and #$04
        beq idle                ; the host let CLK go
        wj 13
        dey
        bne ow
        beq out                 ; not within 3.3 ms: DATA released, motor off
oq:     wj 50
        txa
        beq o1
        dex
        bpl o1                  ; always
idle:   ldx sp0
        txs
        lda #0
        sta PB                  ; lines released
        tax
        tay
i1:     lda PB
        bpl i3
        jmp cmd
i3:     and #$05
        cmp #$04                ; CLK alone: a session start
        beq os
        cmp #$05
        bne i2
        jmp iex
i2:     wj 22
        dex
        bne i1
        dey
        bne i1
        jsr moff                ; about 1.5 s quiet: the session ends (motor off), into out with its
        tax                     ; quiet count done: a session start that races the timeout is still taken
        jmp o1

hi:     .repeat 16, n
        .byte n << 4
        .endrepeat
VARS  = $0800              ; variables: not in the image (the upload and the pokes stop at the code)
t     = VARS + 0
sp0   = VARS + 1
ix    = VARS + 2
hk    = VARS + 3                ; (tb: spare ix, hk, ck, secp upward: the burst's tail pass)
ck    = VARS + 4
secp  = VARS + 5
ctk   = VARS + 6  ; LOAD: the track getb reads, the cached one (ltk), the directory's sector, its entry,
ltk   = VARS + 7  ; the chain's next T/S, the blocks sent
ds    = VARS + 8
off   = VARS + 9
nt    = VARS + 10
ns    = VARS + 11
nc    = VARS + 12
side  = VARS + 13  ; the side the last job read into the cache this command ($FF: none)
cmdb  = VARS + 14
op    = cmdb
trk   = cmdb + 1
nwant = cmdb + 3
want  = cmdb + 4
gen:    tax                     ; LO[x] = t16[x & 15], HI[x] = t16[x >> 4]: made here, not uploaded (tabs81 is the check)
gt:     txa
        and #15
        tay
        lda t16,y
        sta LO,x
        txa
        lsr
        lsr
        lsr
        lsr
        tay
        lda t16,y
        sta HI,x
        inx
        bne gt
        rts
q0:     lda trk
        beq qrs
        lda #40                 ; QUIT, trk 1: the DOS's BAM (buffers 7 and 8: $0A00, $0B00 = our table and BLK) read back, the disk's
        sta $19                 ; track 40 sectors 1, 2 (the 1581's BAM is those two blocks as they are)
        sta JOBT
        lda #1
        sta $1a
        lda #2
        sta JOBS
        lda #$80
        sta $09
        ldx #7
        jsr STROBE
        lda #$80
        jsr job
        lda #$10                ; QUIT, trk 1: back to the DOS, which M-E came from (its stack, PB: the ATN acknowledge
                                ; enable on, as the idle DOS has it ($4001 reads $50), the ATN interrupt)
        sta PB
        lda ICR                 ; the ATN edges seen meanwhile
        lda #$90
        sta ICR
        ldx sp0
        txs
        cli
        rts
qrs:    jmp ($fffc)             ; QUIT, trk 0: the drive's reset
d22:    php                     ; 22 cycles with the jsr: wj's delay, flags kept
        bit $00
        plp
        rts
end:
.assert end <= $073a, error, "srv81: past $073a (the lab showed the DOS wedges on pokes above it; the old image ended at $0734)"
; the send's nibble table: 15 xor the nibble's bits reversed (the lines rd_perm(U) pulls, per flip)
t16:    .byte $0f,$07,$0d,$05,$0b,$03,$09,$01,$0e,$06,$0c,$04,$0a,$02,$08,$00
