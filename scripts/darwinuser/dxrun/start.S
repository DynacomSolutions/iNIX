// dxrun entry points (aarch64 Linux).
    .text
    .globl _start
_start:
    mov x0, sp
    and sp, x0, #~15
    mov x29, #0
    mov x30, #0
    bl dx_main
    mov x8, #94
    svc #0

// dx_jump(pc, sp, x0, x1, x2, x3, x4, x5): enter Darwin code with a clean register file.
    .globl dx_jump
dx_jump:
    mov x16, x0
    mov sp, x1
    mov x0, x2
    mov x1, x3
    mov x2, x4
    mov x3, x5
    mov x4, x6
    mov x5, x7
    mov x6, #0
    mov x7, #0
    mov x8, #0
    mov x9, #0
    mov x10, #0
    mov x11, #0
    mov x12, #0
    mov x13, #0
    mov x14, #0
    mov x15, #0
    mov x17, #0
    mov x18, #0
    mov x19, #0
    mov x20, #0
    mov x21, #0
    mov x22, #0
    mov x23, #0
    mov x24, #0
    mov x25, #0
    mov x26, #0
    mov x27, #0
    mov x28, #0
    mov x29, #0
    mov x30, #0
    br x16

// long dx_clone(flags, stack, ptid, tls, ctid, fn, arg): the child calls fn(arg) on the new stack and exits.
    .globl dx_clone
dx_clone:
    stp x5, x6, [x1, #-16]!
    mov x8, #220
    svc #0
    cbz x0, 1f
    ret
1:  ldp x1, x0, [sp], #16
    blr x1
    mov x8, #93
    svc #0

// Signal return trampoline for rt_sigaction (SA_RESTORER).
    .globl dx_sigrestorer
dx_sigrestorer:
    mov x8, #139
    svc #0

// 14.806: fast-brk return instruction (brk #0x7dc) for PR_INIX_SET_FAST_BRK.
    .globl dx_fast_ret
dx_fast_ret:
    .inst 0xd420fb80

    /* 10.INIX-831: long dx_wsys(volatile u32 *held, long nr, a, b, c, d, e, f): a host system call that waits and must end for a signal
     * that sig_entry held for this thread. The held word is read first; a signal that arrives between that read and the svc (dxrun blocks
     * it until the Darwin call returns, so it would not end the wait) has its context moved to dx_wsys_intr by sig_entry: -EINTR. */
    .globl dx_wsys, dx_wsys_check, dx_wsys_svc, dx_wsys_intr
dx_wsys:
    mov x9, x0
    mov x8, x1
    mov x0, x2
    mov x1, x3
    mov x2, x4
    mov x3, x5
    mov x4, x6
    mov x5, x7
dx_wsys_check:
    ldr w10, [x9]
    cbnz w10, dx_wsys_intr
    /* the test knob (DXRUN_TEST_WSYS_RAISE): the word after held names a signal to raise on this thread here, once */
    ldr w11, [x9, #4]
    cbz w11, dx_wsys_svc
    str wzr, [x9, #4]
    mov x12, x0
    mov x13, x1
    mov x14, x2
    mov x15, x8
    mov x8, #172            /* getpid */
    svc #0
    mov x16, x0
    mov x8, #178            /* gettid */
    svc #0
    mov x1, x0
    mov x0, x16
    mov w2, w11
    mov x8, #131            /* tgkill */
    svc #0
    mov x0, x12
    mov x1, x13
    mov x2, x14
    mov x8, x15
dx_wsys_svc:
    svc #0
    ret
dx_wsys_intr:
    mov x0, #-4
    ret
