; Breadbin processes: table, scheduler, context switch, IRQ, signals
;
; Context switch model: the kernel is not preemptible (in_kernel != 0);
; user code is. Every saved context lives inside a call to `sched`: it
; pushes P, saves SP, ZP $02-$3F and the used part of the stack page into
; the process's save area, then restores another process the same way and
; returns (plp/rts) into *that* process's call to sched.
.include "k.inc"
.import bflush
.import pbuf, p_lib, lib_unref

.segment "BSS"
p_state:  .res MAXPROC
p_pid:    .res MAXPROC
p_ppid:   .res MAXPROC
p_pslot:  .res MAXPROC      ; parent slot ($FF for init)
p_flags:  .res MAXPROC
p_chan:   .res MAXPROC
p_sp:     .res MAXPROC
p_mpage:  .res MAXPROC
p_mlen:   .res MAXPROC
p_sig:    .res MAXPROC
p_exit:   .res MAXPROC
p_cwdino: .res MAXPROC
p_cwddev: .res MAXPROC
p_uid:    .res MAXPROC
p_wk0:    .res MAXPROC      ; sleep deadline (jiffies)
p_wk1:    .res MAXPROC
p_wk2:    .res MAXPROC
p_fd:     .res MAXPROC*NFD
next_pid: .res 1
.ifdef STKWATCH
stk_hwm:      .res 1        ; max stack bytes saved at a switch
stk_hwm_slot: .res 1
stk_hwm_name: .res NAMELEN
stk_kills:    .res 1        ; processes killed for a stack too big to save
.export stk_hwm, stk_hwm_slot, stk_hwm_name, stk_kills
.endif
new_slot: .res 1
wk_ch:    .res 1

.export p_pslot, new_slot, proc_entry, p_uid, sys_getuid, sys_setuid, p_sig

.segment "RODATA"
s_init: .byte "init exited", 0

.segment "INIT"
proc_init:
        ldx #MAXPROC-1
        lda #PS_FREE
@l:     sta p_state,x
        dex
        bpl @l
        lda #1
        sta next_pid
        rts

; p_save: one page per process slot in the RAM under I/O (nothing else uses $D000-$DFFF),
; slot N at $D000 + N*256: the saved zero page ($02-$3F) and stack at 0, the cwd at PCWD and
; the name at PNAME. It is read and written only with interrupts off and $01 one lower
; ($35 -> $34, all RAM): sched's two loops, setup_proc in exec.s, and the windows below.
; Colour RAM and the VIC registers are chips in front of this RAM, not in it.
p_save = $D000
.assert SAVESZ <= PCWD && PCWD + CWDLEN <= PNAME && PNAME + NAMELEN <= 256, error, "slot page layout"
.assert MAXPROC <= 10, error, "slot pages past $D9FF: kernel.cfg says $DA00-$DFFF is free"
.segment "CODE"
; slot_save_ptr: X = slot -> p3 = its page. Preserves X.
slot_save_ptr:
        txa
        ora #>p_save
        sta p3+1
        lda #0
        sta p3
        rts
; slot_ptr: X = slot, A = offset in its page -> p1. Preserves X and Y.
cwd_ptr:
        lda #PCWD
slot_ptr:
        sta p1
        txa
        ora #>p_save
        sta p1+1
        rts
; cwd_get: X = slot -> pbuf = its cwd; cwd_put: X = slot -> its cwd = pbuf. Both return carry
; clear. A window under I/O: interrupts off, all RAM, the caller's I flag back after.
cwd_get:
        jsr cwd_ptr
        php
        sei
        dec $01
        ldy #CWDLEN-1
@g:     lda (p1),y
        sta pbuf,y
        dey
        bpl @g
        bmi io_on
cwd_put:
        jsr cwd_ptr
        php
        sei
        dec $01
        ldy #CWDLEN-1
@p:     lda pbuf,y
        sta (p1),y
        dey
        bpl @p
; io_on: the end of a window, jumped to (not called) with the php still on the stack.
io_on:  inc $01
        plp
        clc
        rts

; sched: switch to the next ready process. Called with in_kernel set.
sched:
        php
        sei
        ldx cur
        cpx #$ff
        beq @pick
        lda p_state,x
        beq @pick           ; free
        cmp #PS_ZOMBIE
        beq @pick
        ; save current context
        tsx
        stx tmp2
.ifdef STKWATCH
        ; debug build: high-water mark of the stack bytes a switch has to save
        lda #$ff
        sec
        sbc tmp2
        cmp stk_hwm
        bcc @nohwm
        sta stk_hwm
        ldx cur
        stx stk_hwm_slot
        jsr slot_save_ptr   ; interrupts are off (sei above)
        dec $01
        ldy #PNAME
@hn:    lda (p3),y
        sta stk_hwm_name-PNAME,y
        iny
        cpy #PNAME+NAMELEN
        bne @hn
        inc $01
        ldx tmp2
@nohwm:
.endif
        cpx #$ff - STKSAVE
        bcs @stkok
        ; the process overflowed its stack area: it cannot be saved, kill it. Its frames
        ; are dead, and proc_exit (page_free, wakeup, ...) must not run on a bad stack,
        ; so the stack is reset first. proc_exit never returns here.
        ldx #$ff
        txs
.ifdef STKWATCH
        inc stk_kills
.endif
        lda #128+11
        jmp proc_exit
@stkok: ldx cur
        lda tmp2
        sta p_sp,x
        jsr slot_save_ptr
        dec $01             ; p_save is under I/O: all RAM for the copy
        ldy #0
@zs:    lda $02,y
        sta (p3),y
        iny
        cpy #ZPSAVE
        bne @zs
        ldx tmp2
@ss:    inx
        lda $0100,x
        sta (p3),y
        iny
        cpx #$ff
        bne @ss
        inc $01

@pick:  ldx cur
        cpx #$ff
        bne @rr
        ldx #MAXPROC-1
@rr:    ldy #MAXPROC
@n:     inx
        cpx #MAXPROC
        bcc @c
        ldx #0
@c:     lda p_state,x
        cmp #PS_READY
        beq @found
        dey
        bne @n
        ; nothing ready: idle with interrupts on until something wakes
        lda #$ff
        sta cur
@idle:  cli
        jsr bflush              ; nothing to run: write changed blocks back now (blk.s)
        sei
        ldx #MAXPROC-1
@il:    lda p_state,x
        cmp #PS_READY
        beq @found
        dex
        bpl @il
        jmp @idle

@found: stx cur
        lda #SLICE
        sta slice
        jsr slot_save_ptr
        dec $01             ; p_save is under I/O
        ldy #0
@zr:    lda (p3),y
        sta $0002,y
        iny
        cpy #ZPSAVE
        bne @zr
        lda p_sp,x
        tax
        txs
@sr:    inx
        lda (p3),y
        sta $0100,x
        iny
        cpx #$ff
        bne @sr
        inc $01
        plp
        rts

; first code a new process runs (via its crafted saved stack)
proc_entry:
        lda #0
        sta in_kernel
        lda #>(user_ret-1)
        pha
        lda #<(user_ret-1)
        pha
        cli
        jmp (k_entry)
user_ret:
        lda #0
        jmp SYS_EXIT

; block_on: A = channel. Sleep until wakeup(channel); then act on signals.
block_on:
        pha
        jsr check_signal
        pla
        ldx cur
        sta p_chan,x
        lda #PS_BLOCKED
        sta p_state,x
        jsr sched
        ; fall through
; check_signal: if the current process has a pending signal, it exits.
check_signal:
        ldx cur
        lda p_sig,x
        beq @r
        ora #$80
        jmp proc_exit
@r:     rts

; wakeup: A = channel. Make every process blocked on it ready.
wakeup:
        php
        sei                 ; the IRQ calls wakeup too: keep wk_ch ours
        sta wk_ch
        ldx #MAXPROC-1
@l:     lda p_state,x
        cmp #PS_BLOCKED
        bne @n
        lda p_chan,x
        cmp wk_ch
        bne @n
        lda #PS_READY
        sta p_state,x
@n:     dex
        bpl @l
        plp
        rts

; ---------------------------------------------------------------------
irq:
        cld
        lda $dc0d           ; acknowledge CIA1 timer
        jsr kbd_scan
        inc ticks
        bne @t
        inc ticks+1
        bne @t
        inc ticks+2
@t:     jsr con_cursor_tick
        lda #CH_TICK
        jsr wakeup
        ; wake sleepers whose deadline has passed
        ldx #MAXPROC-1
@sl:    lda p_state,x
        cmp #PS_BLOCKED
        bne @sn
        lda p_chan,x
        cmp #CH_SLEEP
        bne @sn
        lda ticks
        cmp p_wk0,x
        lda ticks+1
        sbc p_wk1,x
        lda ticks+2
        sbc p_wk2,x
        bcc @sn
        lda #PS_READY
        sta p_state,x
@sn:    dex
        bpl @sl
        ; RUN/STOP in the keyboard buffer -> SIGINT (and drop the key)
        ldx $c6
        beq @nokb
        lda $0276,x
        cmp #$03
        bne @nokb
        dec $c6
        jsr sigint_fg
@nokb:  ; RUN/STOP edge -> SIGINT to foreground processes ($91 bit 7 low = down)
        lda $91
        and #$80
        cmp stop_prev
        beq @stopd
        sta stop_prev
        cmp #0
        bne @stopd          ; released
        jsr sigint_fg
@stopd: ; readers blocked on the keyboard wake when a key is waiting
        lda $c6
        beq @nokey
        lda #CH_KEY
        jsr wakeup
@nokey: lda in_kernel
        bne @kern
        ldx cur
        cpx #$ff
        beq @out
        lda p_sig,x
        bne die_redirect
        dec slice
        bne @out
        lda #1
        sta in_kernel
        jsr sched
        ldx cur
        lda p_sig,x
        bne die_redirect
        lda #0
        sta in_kernel
@out:   jmp irq_exit
@kern:  dec slice
        bne @out
        lda #1
        sta need_resched
        jmp irq_exit
; A process with a pending signal dies here, in user mode. Do not close its files
; with interrupts off (a slow close, say a UCI file, would freeze the machine): make the
; interrupt return into die_stub instead, with I still set in the stacked flags, and
; let die_stub finish the job with interrupts on, as a syscall would.
; BRK (main.s) also comes here after setting p_sig to SIGKILL
.export die_redirect
die_redirect:
        tsx
        lda #<die_stub
        sta $0105,x
        lda #>die_stub
        sta $0106,x
        lda $0104,x
        ora #$04
        sta $0104,x
        jmp irq_exit

die_stub:                   ; runs as the dying process, interrupts off until in_kernel is set
        ldx cur
        lda #1
        sta in_kernel
        lda p_sig,x
        ora #$80
        cli
        jmp proc_exit

sigint_fg:
        ldx #MAXPROC-1
@l:     lda p_state,x
        cmp #PS_READY
        beq @y
        cmp #PS_BLOCKED
        bne @n
@y:     lda p_flags,x
        and #(SP_BG | SP_IGNINT)
        bne @n
        lda #SIGINT
        sta p_sig,x
        lda #PS_READY
        sta p_state,x
@n:     dex
        bpl @l
        rts

; ---------------------------------------------------------------------
; proc_exit: A = exit code. Tear down the current process. Never returns.
proc_exit:
        ldx cur
        sta p_exit,x
        lda p_pid,x
        cmp #1
        bne @notinit
        lda #<s_init
        ldx #>s_init
        jmp panic
@notinit:
        .import con_release
        jsr con_release     ; A = pid: leave raw console mode
        ldx cur
        ; close fds
        txa
        asl a
        asl a
        asl a
        sta tmp3            ; fd base index
        ldy #0
@fd:    sty k_n
        ldx tmp3
        lda p_fd,x
        cmp #$ff
        beq @fdn
        pha
        lda #$ff
        sta p_fd,x
        pla
        jsr oft_unref
@fdn:   inc tmp3
        ldy k_n
        iny
        cpy #NFD
        bne @fd
        ; free memory
        ldx cur
        lda p_mpage,x
        ldy p_mlen,x
        jsr page_free
        ldx cur
        lda p_lib,x             ; and its shared library's reference
        jsr lib_unref
        ; reparent children to init (slot of pid 1)
        jsr find_init
        stx tmp2
        ldy #MAXPROC-1
@ch:    lda p_state,y
        beq @chn
        lda p_pslot,y
        cmp cur
        bne @chn
        lda tmp2
        sta p_pslot,y
        lda #1
        sta p_ppid,y
@chn:   dey
        bpl @ch
        lda #CH_CHILD
        ora tmp2
        jsr wakeup          ; init may have new zombies to reap
        ldx cur
        lda #PS_ZOMBIE
        sta p_state,x
        lda p_pslot,x
        ora #CH_CHILD
        jsr wakeup
        jsr sched           ; does not return: zombies are never resumed

; find_init: X = slot of pid 1
find_init:
        ldx #MAXPROC-1
@l:     lda p_state,x
        beq @n
        lda p_pid,x
        cmp #1
        beq @r
@n:     dex
        bpl @l
@r:     rts

; find_pid: A = pid -> X = slot, carry clear; carry set if none
find_pid:
        ldx #MAXPROC-1
@l:     ldy p_state,x
        beq @n
        cmp p_pid,x
        beq @f
@n:     dex
        bpl @l
        sec
        rts
@f:     clc
        rts

; ---- syscalls ----
sys_exit:
        and #$7f
        pha
        jsr bflush_all      ; a program's writes are on the disk before its parent goes on
        pla
        bcc @x              ; a write-back failed: exit 0 becomes 1, so the loss is not silent
        bne @x
        lda #1
@x:     jmp proc_exit

; wait(A = pid or $FF, X = flags) -> A = pid, X = exit code
sys_wait:
        sta sb0
        stx sb1
@again: lda #0
        sta sb2             ; found a matching child
        ldy #MAXPROC-1
@l:     lda p_state,y
        beq @n
        lda p_pslot,y
        cmp cur
        bne @n
        lda sb0
        cmp #$ff
        beq @m
        cmp p_pid,y
        bne @n
@m:     inc sb2
        lda p_state,y
        cmp #PS_ZOMBIE
        bne @n
        lda #PS_FREE
        sta p_state,y
        lda p_pid,y
        ldx p_exit,y
        clc
        rts
@n:     dey
        bpl @l
        lda sb2
        bne @wait
        lda #ECHILD
        sec
        rts
@wait:  lda sb1
        and #W_NOHANG
        beq @blk
        lda #0
        clc
        rts
@blk:   lda cur
        ora #CH_CHILD
        jsr block_on
        jmp @again

; kill(A = pid, X = signal)
sys_kill:
        stx tmp0
        cmp #1
        beq @perm
        jsr find_pid
        bcs @srch
        lda p_state,x
        cmp #PS_ZOMBIE
        beq @srch
        lda tmp0
        beq @ok
        sta p_sig,x
        lda p_state,x
        cmp #PS_BLOCKED
        bne @ok
        lda #PS_READY
        sta p_state,x
@ok:    clc
        rts
@perm:  lda #EPERM
        sec
        rts
@srch:  lda #ESRCH
        sec
        rts

sys_getpid:
        ldx cur
        lda p_pid,x
        clc
        rts

sys_yield:
        jsr sched
        clc
        rts

; sleep(A/X = jiffies)
sys_sleep:
        ldy cur
        sei
        clc
        adc ticks
        sta p_wk0,y
        txa
        adc ticks+1
        sta p_wk1,y
        lda ticks+2
        adc #0
        sta p_wk2,y
        cli
@l:     ldy cur
        sei
        lda ticks
        cmp p_wk0,y
        lda ticks+1
        sbc p_wk1,y
        lda ticks+2
        sbc p_wk2,y
        cli
        bcs @done
        lda #CH_SLEEP
        jsr block_on
        jmp @l
@done:  clc
        rts

; getuid() -> A = uid
sys_getuid:
        ldx cur
        lda p_uid,x
        clc
        rts

; setuid(A = uid): only uid 0 (root) may change it
sys_setuid:
        ldx cur
        ldy p_uid,x
        bne @perm
        sta p_uid,x
        clc
        rts
@perm:  cmp p_uid,x
        beq @ok
        lda #EPERM
        sec
        rts
@ok:    clc
        rts

; time() -> A/X/Y = jiffies lo/mid/hi
sys_time:
        sei
        lda ticks
        ldx ticks+1
        ldy ticks+2
        cli
        clc
        rts

; procinfo(A = slot, r0 = buf[16]): pid ppid state flags pages name[11]
sys_procinfo:
        cmp #MAXPROC
        bcs @no
        tax
        lda p_state,x
        beq @no
        ldy #0
        lda p_pid,x
        sta (r0),y
        iny
        lda p_ppid,x
        sta (r0),y
        iny
        lda p_state,x
        sta (r0),y
        iny
        lda p_flags,x
        sta (r0),y
        iny
        lda p_mlen,x
        sta (r0),y
        ; name: (p1),y with p1 = name - 5 lines up with buf+5..15
        lda #PNAME-5
        jsr slot_ptr
        ldy #5
        php
        sei
        dec $01
@nl:    lda (p1),y
        sta (r0),y
        iny
        cpy #16
        bne @nl
        jmp io_on
@no:    sec
        lda #ESRCH
        rts

.export find_init
