; sil: the silencer for a passive 1541 during an ATN-link burst to another drive (fast2.md, path step 2).
; Uploaded by M-W into a buffer the DOS gave out ("#" channel), started by M-E, so it runs in the DOS's
; command context and returns to it by RTS: open files, channels and the BAM stay as they were.
; Position independent (branches and I/O only), but its loop timing holds only when it starts at a page
; boundary (a branch's cycles depend on crossing a page): load it at offset 0 of the buffer.
;
; The 1541 pulls DATA in hardware while ATN (PB7, 1 = asserted) differs from ATNA (PB4), so a passive
; drive must follow every ATN edge with ATNA, as fast as the active drive answers (13 cycles).
;   - Released: poll the VIA1 interrupt flags. With interrupts off, IFR bit 7 is the OR of the enabled
;     flags: CA1 (the ATN assert edge, enabled and set to that edge by the DOS) and T1 (ours). One bit
;     tells an edge and a timeout apart from nothing, so the timeout costs the loop no cycles.
;   - On the flag: ATNA on first, then look at T1. A pure timeout (no edge) leaves ATNA on with ATN
;     released for 13 cycles: drive 9 pulls DATA that long, once a period, only after T with no
;     release edge (quiet). Protocol rule: nothing reads DATA as a level during quiet.
;   - Asserted: poll PB7 (the release edge has no flag at the DOS's CA1 edge), ATNA off on release.
;   - Each edge gets one 4-cycle chore after its write (CA1 clear; T1 restart), which ends by 20 after
;     the edge; the next poll's read is by 23 (assert side) or 24 (release side) after it, so an edge
;     17 or more drive cycles after the last is still answered within 13.
;   - T1 restarts on every release edge, so it runs out only after T with no release edge. The timeout
;     path (tmo) is blind to ATN for up to 65 cycles: the host must read the first flip after quiet
;     (the first of every block) late enough (the wake rule, fast2.md), and must not stall a burst for T.
;     The wake also covers an assert that coincides with a timeout: tmo sends it to the assert poll
;     late, whose first read is 31 after it, so a release 18 on would be answered at about 19.
; Exit: the host holds CLK and DATA with ATN released. A timeout that sees both held (N samples, 17
; cycles apart, so a 13-cycle glitch of another silenced drive, with up to 3 us of slow rise, covers
; at most one) and no release edge
; since the last timeout counts one; K in a row end it. T1 restarts at TH after a release edge, at TH+1
; after a timeout: the latch high byte tells the two apart. T = TH x 256, T' = (TH+1) x 256 + 30..38
; (T1 out to the restart's write): the exit comes (K-1) T' to K T' after the hold starts (K T' when the
; hold follows a timeout in quiet, the usual case); any protocol hold with both lines held must be
; shorter than (K-1) T', the exit signal longer than K T'. The host must not assert ATN during the
; exit signal: an assert just after the last sample is lost (its CA1 flag is cleared on the way out).
; Start: wait for the DOS's jobs to finish (interrupts on), then interrupts off; wait for CLK released
; (a level another drive left, such as a busy server, is no answer); hold DATA ("up"); the host
; answers by holding CLK; release DATA and mirror. The host then releases CLK. If either wait sees
; nothing for about 0.85 s, the drive goes back to its DOS unsilenced (any ATN edge it saw is kept for
; the DOS). The job loop and the motor timer are frozen until the exit. VIA1's IER, ACR, T1 latches
; and port B are put back.
; A 1571 (its ROM has '7' at $E5C6, busscan.s; the 1541 family '4'; Krill's loader reads '7' on a 1570
; too, untested here) may run at 2 MHz (VIA1 PA bit 5, set by "U0>M1" or a 128): every cycle count above
; assumes 1 MHz, so the silencer drops the clock bit for its run and puts port A back on the way out. PA is
; read and written at $180F, the no-handshake copy: $1801 would clear the CA1 flag the DOS may still owe a
; look. T1 left running at the exit then counts at 2 MHz: the DOS's first interval after it is short.
; Any other ROM is taken to run at 1 MHz: the host sends sil.s only to a drive that reads '4' or '7'.
; Lab parameters: TH (T1 high byte, latch low 0), K, N.
.ifndef TH
TH = $20                        ; T 8192 cycles, 8.2 ms
.endif
.ifndef K
K = 4
.endif
.ifndef N
N = 6
.endif
PB   = $1800
PA   = $1801                    ; reading it clears CA1
PAN  = $180f                    ; port A without the handshake: the 1571's clock bit (5)
ID   = $e5c6                    ; '7' in a 1571's ROM, '4' in a 1541's
T1CL = $1804
T1CH = $1805
T1LL = $1806
T1LH = $1807
ACR  = $180b
IFR  = $180d
IER  = $180e

        .org $0300              ; any page start: nothing below refers to its own address
start:  php
        cli
jw:     ldx #5                  ; the job queue: every command byte with bit 7 clear (done)
jw1:    lda $00,x
        bmi jw
        dex
        bpl jw1
        sei
        lda ID
        cmp #'7'
        bne n71                 ; not a 1571: nothing pushed (the exit asks again)
        lda PAN
        pha                     ; restored last
        and #$df
        sta PAN                 ; 1 MHz
n71:    lda PB
        pha                     ; restored on exit, in this order
        lda IER
        pha
        lda T1LH
        pha
        lda T1LL
        pha
        lda ACR
        pha
        and #$3f
        sta ACR                 ; T1 one-shot, PB7 not an output
        lda #K
        pha                     ; the exit count
        ldy #$00                ; released: ATNA off, CLK and DATA released
        sty T1LL
        sty PB
        ldx #$00
hr:     lda PB
        and #$04
        beq hu                  ; CLK released: up
        inx
        bne hr
        iny
        bne hr
        beq out                 ; always
hu:     lda #$02
        sta PB                  ; DATA held: up
hs:     lda PB
        and #$04
        bne go                  ; the host holds CLK
        inx
        bne hs
        iny
        bne hs
out:    pla                     ; the count; IER, T1 untouched so far
        bne ex2                 ; always (K > 0)
go:     ldy #$00
        lda #$7f
        sta IER
        lda #$c2
        sta IER                 ; CA1 and T1 only (flags only: interrupts are off)
        ldx #TH
        stx T1CH                ; T1 runs, marked as a release edge
        lda #$10                ; asserted: ATNA on
        sty PB                  ; DATA released: mirroring
        bit PA                  ; no stale ATN edge
rel:    bit IFR
        bpl rel
        sta PB                  ; ATNA on                                   <= 13 after the edge
        bvs tmo
ed:     bit PA                  ; this edge's flag off
asr:    bit PB                  ; read by 23 after the assert edge
        bmi asr
        sty PB                  ; ATNA off                                  <= 13 after the edge
        stx T1CH                ; T1 from this edge, its flag off
        bpl rel                 ; always (N clear); read by 24 after the edge
tmo:    bit PB
        bmi ed                  ; an edge as well: ATNA stays on
        sty PB                  ; only the timer: ATNA off again, 13 after it went on
        ldx T1LH                ; TH+1: no release edge since the last timeout
        lda #TH + 1
        sta T1CH                ; T1 again, marked as ours, its flag off
        pla                     ; the count
        cpx #TH + 1
        beq tm1
        lda #K                  ; a release edge since: start over
tm1:    tax
        ldy #N
cf:     lda PB                  ; ATN released, CLK and DATA held, N times
        and #$85
        cmp #$05
        bne nq
        nop
        dey
        bne cf
        dex
        beq ex
        txa
        bne tm2                 ; always
nq:     lda #K
tm2:    pha
        ldx #TH
        ldy #$00
        lda #$10
        bne rel                 ; always
ex:     lda #$7f
        sta IER
        lda T1CL                ; T1's flag off
        bit PA                  ; the ATN flag off: the DOS sees no stale edge
ex2:    pla
        sta ACR
        pla
        sta T1LL
        pla
        sta T1LH                ; latches only: T1 is not restarted
        pla
        sta IER                 ; bit 7 reads back 1: the DOS's set again
        pla
        sta PB
        lda ID
        cmp #'7'
        bne x71
        pla
        sta PAN                 ; the clock as it was
x71:    plp
        rts
silend:
        .assert silend - start <= 256, error, "sil must fit one page"
