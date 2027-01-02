; Breadbin kernel: boot stub, init, panic
.include "k.inc"

.import __IECBUS_LOAD__, __IECBUS_RUN__, __IECBUS_SIZE__, __CODE_SIZE__, __RODATA_SIZE__, __DATA_SIZE__
.import __JUMPTAB_LOAD__, __JUMPTAB_RUN__, __BSS_RUN__, __BSS_SIZE__
.import die_redirect, p_sig
.import __CODEHI_LOAD__, __CODEHI_RUN__, __CODEHI_SIZE__
.import __CODE_LOAD__, __CODE_RUN__
.assert __CODE_LOAD__ = __IECBUS_LOAD__ + __IECBUS_SIZE__, error, "the stub copies IECBUS and CODE as one run"
.assert __CODE_RUN__ = __IECBUS_RUN__ + __IECBUS_SIZE__, error, "the stub copies IECBUS and CODE as one run"
.assert __CODEHI_RUN__ + __CODEHI_SIZE__ <= $fffa, error, "CODEHI runs into the hardware vectors"

.segment "ZEROPAGE"
cur:          .res 1    ; current process slot, $FF = none
in_kernel:    .res 1    ; nonzero while executing kernel code
need_resched: .res 1
slice:        .res 1
ticks:        .res 3    ; jiffies since boot
p1:           .res 2    ; kernel pointers (not preserved across blocking)
p2:           .res 2
p3:           .res 2
p4:           .res 2
k_a:          .res 1
k_x:          .res 1
k_n:          .res 1

tmp0:         .res 1
tmp1:         .res 1
tmp2:         .res 1
tmp3:         .res 1
stop_prev:    .res 1
intr_pending: .res 1

; ---------------------------------------------------------------------
.segment "LOADADDR"
        .word $0801

.segment "STUB"
        ; 10 SYS2061
        .word basic_end, 10
        .byte $9e, "2061", 0
basic_end:
        .word 0
stub:
        sei
        cld
        ; copy IECBUS+CODE+RODATA+DATA (one run, in that order: kernel.cfg) to its run address
        lda #<__IECBUS_LOAD__
        sta $fb
        lda #>__IECBUS_LOAD__
        sta $fc
        lda #<__IECBUS_RUN__
        sta $fd
        lda #>__IECBUS_RUN__
        sta $fe
        ldx #>(__IECBUS_SIZE__ + __CODE_SIZE__ + __RODATA_SIZE__ + __DATA_SIZE__ + 255)
        jsr stub_copy
        lda #<__JUMPTAB_LOAD__
        sta $fb
        lda #>__JUMPTAB_LOAD__
        sta $fc
        lda #<__JUMPTAB_RUN__
        sta $fd
        lda #>__JUMPTAB_RUN__
        sta $fe
        ldx #1
        jsr stub_copy
        lda #<__CODEHI_LOAD__
        sta $fb
        lda #>__CODEHI_LOAD__
        sta $fc
        lda #<__CODEHI_RUN__
        sta $fd
        lda #>__CODEHI_RUN__
        sta $fe
        ldx #>__CODEHI_SIZE__   ; whole pages, then the rest byte by byte: the copy must not run
        beq @tail               ; past the end of CODEHI (it ends close to the top of RAM)
        jsr stub_copy
@tail:  ldy #0
@tl:    cpy #<__CODEHI_SIZE__
        beq @td
        lda ($fb),y
        sta ($fd),y
        iny
        bne @tl
@td:
        ; the hardware vectors live in RAM now: write them under the ROM first
        lda #<nmi_handler
        sta $fffa
        lda #>nmi_handler
        sta $fffb
        lda #<irq_entry
        sta $fffe
        lda #>irq_entry
        sta $ffff
        lda #$35            ; BASIC and KERNAL out, I/O in: RAM at $A000 and $E000
        sta $01
        jmp kmain
stub_copy:                  ; copy X pages ($fb) -> ($fd)
        ldy #0
@l:     lda ($fb),y
        sta ($fd),y
        iny
        bne @l
        inc $fc
        inc $fe
        dex
        bne @l
        rts

; ---------------------------------------------------------------------
.segment "INIT"
banner: .byte "breadbox 0.2.2", 10
        .byte "based on breadbin by kpatronas@gmail.com", 0
s_mem:  .byte "memory: ", 0
s_kb:   .byte " pages free", 10, 0
s_reu:  .byte "reu: ", 0
s_reuk: .byte " x 64k", 10, 0
s_noreu: .byte "reu: none", 10, 0
.segment "RODATA"
s_init: .byte "/bin/init", 0
s_noinit: .byte "cannot start /bin/init", 0
s_panic: .byte 10, "kernel panic: ", 0
s_mount: .byte "cannot mount root filesystem", 0

.segment "INIT"
; Everything marked INIT runs from where the loader put it, before the first page is
; allocated, and is not copied up: its pages go to the user pool. Nothing may call it
; once kmain_run has started (spawn_kernel allocates).
kmain:
        ldx #$ff
        txs
        lda #0
        sta $d020
        sta $d021
        ; clear kernel BSS (exactly: the jump table sits right after it)
        lda #<__BSS_RUN__
        sta p1
        lda #>__BSS_RUN__
        sta p1+1
        lda #<__BSS_SIZE__
        sta p2
        lda #>__BSS_SIZE__
        sta p2+1
        ldy #0
@z:     lda p2
        ora p2+1
        beq @zd
        tya
        sta (p1),y
        inc p1
        bne @zn
        inc p1+1
@zn:    lda p2
        bne @zl
        dec p2+1
@zl:    dec p2
        jmp @z
@zd:    lda #0
        ldx #$1f
@zz:    sta $40,x
        dex
        bpl @zz
        lda #$ff
        sta cur
        lda #1
        sta in_kernel

        jsr kbd_init
        jsr con_init
        lda #<banner
        ldx #>banner
        jsr con_puts_ax
        jsr mem_init
        jsr proc_init
        jsr file_init
        cli
        jsr blk_init
        lda #<s_mem
        ldx #>s_mem
        jsr con_puts_ax
        lda free_pages
        ldx #0
        jsr con_dec
        lda #<s_kb
        ldx #>s_kb
        jsr con_puts_ax
        lda reu_banks
        beq @noreu
        lda #<s_reu
        ldx #>s_reu
        jsr con_puts_ax
        lda reu_banks
        ldx #0
        jsr con_dec
        lda #<s_reuk
        ldx #>s_reuk
        jsr con_puts_ax
        jmp @mount
@noreu: lda #<s_noreu
        ldx #>s_noreu
        jsr con_puts_ax
@mount: jsr fs_mount
        bcc @ok
        lda #<s_mount
        ldx #>s_mount
        jmp panic
@ok:    jmp kmain_run

.segment "CODE"
kmain_run:
        lda #<s_init
        ldx #>s_init
        jsr spawn_kernel
        bcc @run
        lda #<s_noinit
        ldx #>s_noinit
        jmp panic
@run:   sei
        jmp sched           ; never returns here (cur = $FF, nothing saved)

nmi_handler:
        rti

; Hardware IRQ/BRK entry: save the registers in the order the scheduler
; expects (A, X, Y), then dispatch on the B flag of the pushed status.
irq_entry:
        pha
        txa
        pha
        tya
        pha
        tsx
        lda $0104,x
        and #$10
        bne brk_handler
        jmp irq

; irq_exit: leave an interrupt (registers saved by irq_entry)
irq_exit:
        pla
        tay
        pla
        tax
        pla
        rti

; BRK from user code kills the process (SIGKILL, status $89) and does not panic. A BRK in
; the kernel, or with no process running, still panics.
brk_handler:
        lda in_kernel
        bne @panic
        ldx cur
        cpx #$ff
        beq @panic
        lda #SIGKILL
        sta p_sig,x
        jmp die_redirect
@panic: lda #<s_brk
        ldx #>s_brk
        ; fall through
; panic: print message (A/X) and halt
panic:
        sei
        pha
        txa
        pha
        lda #<s_panic
        ldx #>s_panic
        jsr con_puts_ax
        pla
        tax
        pla
        jsr con_puts_ax
@h:     inc $d020
        jmp @h

.segment "RODATA"
s_brk:  .byte "brk", 0
