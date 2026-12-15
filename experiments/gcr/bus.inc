; bus.inc: hbus, the bus probe of the hook (hookres.s) and LD (ld.s), fast2.md "Other devices (lane H)". The
; includer defines kcall (a KERNAL call: the hook's trampoline, LD's plain JSR), LISTEN, UNLSN and bo.
; hbus: LISTEN n, UNLISTEN for n = 4..30 but 8, by the KERNAL. LISTEN leaves ATN held; a device that is
; not n lets go of DATA once it has taken the byte, so the UNLISTEN finds no acknowledge (ST $80) unless n
; answers (ST 0). Any other ST is drive 8 (or another) still deciding when the UNLISTEN starts: it holds
; DATA, then no one takes the byte (ST $03; VICE, right after a LOAD or a QUIT). That n is asked again, 8
; times at most; then it counts as present. C clear: n (bo) answered or stayed unclear; C set: none did.
; $90 left 0.
hbus:   ldy #4
hu1:    sty bo
        cpy #8
        beq hu2
        lda #80
        sta hbt
hu4:    lda bo
        kcall LISTEN
        kcall UNLSN
        lda $90
        sta $dbe5               ; TEMP debug: the last ST
        ldx bo
        stx $dbe6               ; and n
        ldx #0
        stx $90
        cmp #$80
        beq hu2                 ; no one at n
        tax
        clc
        beq hu3                 ; n answered
        dec hbt
        bne hu4
        rts
hu2:    ldy bo
        iny
        cpy #31
        bcc hu1
hu3:    rts
hbt:    .byte 0
