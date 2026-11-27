; sil81: the silencer for a passive 1581 during an ATN-link burst to another drive (fast2.md, path step 3).
; Same contract as sil.s, which it shares the host side with (h9.s): uploaded by M-W into a buffer the
; DOS gave out ("#" channel), started by M-E, returns to the DOS by RTS with its state intact.
; Position independent; no cycle-exact loop, so any address will do.
;
; On the 1581 the ATN acknowledge is an enable (CIA port B bit 4), not an XOR with ATN as on the 1541
; (the idea is Krill's, "Loader by Krill", drvslnc81, studied, not copied): with it clear and interrupts
; off, nothing in the drive pulls DATA whatever ATN does, so the silencer needs no mirror loop. Port B
; has the 1541's layout: DATA in 0, DATA out 1, CLK in 2, CLK out 3, ATNA enable 4, ATN in 7.
; Start: wait for the DOS's jobs ($02-$0A, bit 7 set while pending) with interrupts on, then interrupts
; off; wait for CLK released (a level left by another drive, such as a busy server, is no answer); hold
; DATA ("up"); the host answers by holding CLK; release DATA and stay off the bus. If no answer comes
; within about 0.43 s (each wait: 65536 passes of 13 cycles), DATA is released and the drive goes
; back to its DOS unsilenced.
; Exit: the host holds CLK and DATA with ATN released (sil.s's exit signal). The drive samples port B
; every 15 cycles (7.5 us at 2 MHz); a sample that is not exactly that restarts the count, and DH x 256
; samples in a row (DH x 1.92 ms) end it. A 13-cycle DATA glitch of a silenced 1541 cannot break a run,
; because DATA is held throughout the signal anyway. Any protocol hold with both lines held
; and ATN released must be shorter than both silencers' bound, (K-1) T' of sil.s (25.4 ms at its
; defaults); the exit signal longer than both, K T' + T of sil.s (42 ms).
; On the way out, reading the ICR drops the FLAG (ATN) edges the burst left: the DOS's IRQ would
; otherwise take one for a pending ATN. It also drops at most one controller tick (timer B), which is
; harmless. As with sil.s, the host must not assert ATN during the exit signal. Port B is put back.
; Lab parameter: DH.
.ifndef DH
DH = 14                         ; 26.9 ms: inside sil.s's (K-1) T' .. K T' at its defaults (25.4 .. 33.9)
.endif
PB  = $4001
ICR = $400d

        .org $0300
start:  php
        cli
jw:     ldx #8                  ; the job queue, $02-$0A
jw1:    lda $02,x
        bmi jw
        dex
        bpl jw1
        sei
        lda PB
        pha
        ldx #0
        ldy #0
        lda #$00
        sta PB                  ; ATNA off, lines released
hr:     lda PB
        and #$04
        beq hu                  ; CLK released: up
        inx
        bne hr
        iny
        bne hr
        beq out                 ; always
hu:     lda #$02
        sta PB                  ; DATA held, ATNA off: up
hs:     lda PB
        and #$04
        bne go                  ; the host holds CLK
        inx
        bne hs
        iny
        bne hs
out:    lda ICR
        pla
        sta PB                  ; not silenced: back as it was
        plp
        rts
go:     lda #$00
        sta PB                  ; DATA released: silent
nq:     ldx #0
        ldy #DH
cf:     lda PB                  ; ATN released, CLK and DATA held
        and #$85
        cmp #$05
        bne nq
        dex
        bne cf
        dey
        bne cf
        beq out                 ; always: the FLAG (ATN) edges off, port B back
silend:
        .assert silend - start <= 256, error, "sil81 must fit one page"
