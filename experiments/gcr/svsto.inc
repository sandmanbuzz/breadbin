; svsto.inc: sv.s's v_sto (PIC: branches only), in SVX, or in the run image in a BENCH build (blog's room)
; v_sto: the drive gone from the session (a DOS error in its block change, 72, 25, ...: the DOS left for its
; idle loop, buffer 0 still ours). The message read ("nn,text,tt,ss": the error and the last two numbers), then
; v_wfix by M-E with them (the M-E's own parse set "00, OK"): buffer 0 back and the same error raised again
; ($E645 with A and $80/$81, as the DOS's own), then CLOSE as the ROM's SAVE does
v_stoi:
        inc v_nto
        lda v_sb
        sta $dd00
        lda #0
        sta $90
        jsr ktalk
        jsr acp
        asl
        asl
        asl
        asl
        sta v_er
        jsr acp
        and #$0f
        ora v_er
        sta v_er
v_se1:    bit $90
        bvs v_se3
        jsr acp
        cmp #13
        beq v_se3
        cmp #','
        bne v_se2
        lda v_n1                  ; a field ends: the last two numbers kept
        sta v_n0
        lda #0
        sta v_n1
        beq v_se1
v_se2:    and #$0f                ; n1 = 10 n1 + digit (garbage in the text field, dropped at its comma)
        sta v_tm
        lda v_n1
        asl
        asl
        adc v_n1
        asl
        adc v_tm
        sta v_n1
        clv
        bvc v_se1               ; (always)
v_se3:    jsr unt
        lda v_er                  ; "00, OK" (given up, or the drive late): 25, WRITE ERROR, never a success
        bne v_se6
        lda #$25
        sta v_er
v_se6:    lda #$83                  ; the ROM's SAVE after a DOS error: its bytes and the CLOSE met no listener
        sta v_st
        ldx #v_sme - svst         ; M-E v_m3: the error, its track and sector ($0205-$0207), then v_m3
        jsr kss
        lda #<v_m3
        jsr kout
        lda #>v_m3
        jsr kout
        lda v_er
        jsr kout
        lda v_n0
        jsr kout
        lda v_n1
        jsr kout
        lda #v_m3e - v_m3
        sta v_n
        jsr v_src
        jsr kul
        jmp v_sd5
