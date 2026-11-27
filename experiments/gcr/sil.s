; sil: the silencer for a passive 1541 during an ATN-link burst to another drive (fast2.md, path step 2).
; Uploaded by M-W into a buffer the DOS gave out ("#" channel), started by M-E, so it runs in the DOS's
; command context and returns to it by RTS: open files, channels and the BAM stay as they were.
; Position independent (branches and I/O only): it runs from whichever buffer page the DOS chose.
;
; The 1541 pulls DATA in hardware while ATN (PB7, 1 = asserted) differs from ATNA (PB4), so a passive
; drive must follow every ATN edge with ATNA, as fast as the active drive answers (about 13 cycles).
;   - Released: poll the VIA1 interrupt flags. With interrupts off, IFR bit 7 is the OR of the enabled
;     flags: CA1 (the ATN assert edge, already enabled and set to that edge by the DOS) and T1 (ours).
;     One bit tells an edge and a timeout apart from nothing, so the timeout costs the loop no cycles.
;   - On the flag: ATNA on first, then look at T1. A pure timeout (no edge) leaves ATNA on with ATN
;     released for about 10 cycles: drive 9 pulls DATA that long, once a period, only after T with
;     no release edge (quiet: the active drive busy, or the exit signal).
;   - Asserted: poll PB7 (the release edge has no flag at the DOS's CA1 edge), ATNA off on release.
;   - T1 restarts on every release edge, so it only runs out after T with no edge. Each edge gets one
;     4-cycle chore after its write (the CA1 clear, the T1 restart), which ends by 20 cycles after the
;     edge: the next edge (18 host cycles on at the soonest, 17.6 drive cycles at NTSC) is then still
;     seen within 13.
; Exit: the host holds CLK and DATA with ATN released; K timeouts in a row that see both held (K x T
; to (K+1) x T) end it. A burst cannot produce that unless the host stalls for K x T with ATN released
; and the active drive showing 1,1: the kernel must not stall a burst that long.
; Start: hold DATA ("up"); the host answers by holding CLK; release DATA and mirror. The host then
; releases CLK. Assumes no DOS job is running (M-E runs after the command, jobs done).
; Lab parameters: TH (T1 high byte, latch low 0: T = TH x 256 cycles), K.
.ifndef TH
TH = $20                        ; 8192 cycles, 8.2 ms
.endif
.ifndef K
K = 4
.endif
PB   = $1800
PA   = $1801                    ; reading it clears CA1
T1CL = $1804
T1CH = $1805
T1LL = $1806
IFR  = $180d
IER  = $180e

        .org $0300              ; any page: nothing below refers to its own address
start:  php
        sei
        lda PB
        pha                     ; the DOS's port value, restored on exit
        lda #K
        pha                     ; the exit count
        ldy #$00                ; released: ATNA off, CLK and DATA released
        sty T1LL
        lda #$02
        sta PB                  ; DATA held: up
hs:     lda PB
        and #$04
        beq hs                  ; until the host holds CLK
        lda #$c0
        sta IER                 ; + T1 (flags only: interrupts are off)
        ldx #TH
        stx T1CH                ; T1 runs
        lda #$10                ; asserted: ATNA on
        sty PB                  ; DATA released: mirroring
        bit PA                  ; no stale ATN edge
rel:    bit IFR
        bpl rel
        sta PB                  ; ATNA on                                   <= 13 after the edge
        bvs tmo
ed:     bit PA                  ; this edge's flag off: done by 20, the release is 18 on at the soonest
asr:    bit PB                  ; and is still seen within 13 (the poll starts by 21)
        bmi asr
        sty PB                  ; ATNA off                                  <= 13 after the edge
        stx T1CH                ; T1 from this edge, its flag off (polling again by 20)
        bpl rel                 ; always (N clear)
tmo:    bit PB
        bmi ed                  ; an edge as well
        sty PB                  ; only the timer: ATNA off again
        stx T1CH
        lda PB
        and #$05
        cmp #$05                ; C: CLK and DATA both held
        pla
        bcc rz
        sbc #1
        beq ex
        bne pu
rz:     lda #K
pu:     pha
        lda #$10
        bne rel                 ; always
ex:     lda #$40
        sta IER                 ; T1 off
        lda T1CL                ; its flag off
        bit PA                  ; the ATN flag off: the DOS sees no stale edge
        pla
        sta PB
        plp
        rts
silend:
