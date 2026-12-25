// 10.INIX-686: a probe of how dxrun enters the Darwin kernel, written for this row (no Apple code). A static Darwin executable like the
// 10.INIX-676 PAC probe: no dyld, no shared cache, raw BSD calls through svc #0x80. scripts/darwinuser/trap686.py builds and runs it.
// It must print the same lines whether dxrun rewrites its instructions (the default) or leaves them alone under the dxtrap plugin
// (DXRUN_NOPATCH=1), and also with qemu's -one-insn-per-tb, where every mrs ends a translation block.
//   1 regs     a BSD call (getpid, 20) returns its value in x0, carry clear, and keeps x1..x17 and x19..x30
//   2 errno    a failing BSD call (close(-1), 6) returns EBADF (9) in x0 with carry set
//   3 tsd      the platform call (x16 = 0x80000000, x3 = 2) sets the thread's TSD base; mrs TPIDRRO_EL0 then reads it back
//   4 cpu      mrs TPIDR_EL0 reads 0 (Darwin keeps the CPU number there; dxrun has one CPU number, 0)
//   5 indirect syscall(2) (x16 = 0, number in x0): getpid again, same value
        .text
        .globl  _start
        .p2align 2
_start:
        // 1. registers across a call
        mov     x1, #0x101
        mov     x2, #0x102
        mov     x3, #0x103
        mov     x4, #0x104
        mov     x5, #0x105
        mov     x6, #0x106
        mov     x7, #0x107
        mov     x8, #0x108
        mov     x9, #0x109
        mov     x10, #0x10a
        mov     x11, #0x10b
        mov     x12, #0x10c
        mov     x13, #0x10d
        mov     x14, #0x10e
        mov     x15, #0x10f
        mov     x17, #0x111
        mov     x19, #0x113
        mov     x20, #0x114
        mov     x21, #0x115
        mov     x22, #0x116
        mov     x23, #0x117
        mov     x24, #0x118
        mov     x25, #0x119
        mov     x26, #0x11a
        mov     x27, #0x11b
        mov     x28, #0x11c
        mov     x29, #0x11d
        adr     x30, after1
        mov     x16, #20                  // getpid
        svc     #0x80
after1: b.cs    fail_regs
        cmp     x0, #0
        b.le    fail_regs
        mov     x23, x0                   // keep the pid (x23's value is checked first)
        cmp     x2, #0x102
        b.ne    fail_regs
        cmp     x3, #0x103
        b.ne    fail_regs
        cmp     x4, #0x104
        b.ne    fail_regs
        cmp     x5, #0x105
        b.ne    fail_regs
        cmp     x6, #0x106
        b.ne    fail_regs
        cmp     x7, #0x107
        b.ne    fail_regs
        cmp     x8, #0x108
        b.ne    fail_regs
        cmp     x9, #0x109
        b.ne    fail_regs
        cmp     x10, #0x10a
        b.ne    fail_regs
        cmp     x11, #0x10b
        b.ne    fail_regs
        cmp     x12, #0x10c
        b.ne    fail_regs
        cmp     x13, #0x10d
        b.ne    fail_regs
        cmp     x14, #0x10e
        b.ne    fail_regs
        cmp     x15, #0x10f
        b.ne    fail_regs
        cmp     x16, #20
        b.ne    fail_regs
        cmp     x17, #0x111
        b.ne    fail_regs
        cmp     x19, #0x113
        b.ne    fail_regs
        cmp     x20, #0x114
        b.ne    fail_regs
        cmp     x21, #0x115
        b.ne    fail_regs
        cmp     x22, #0x116
        b.ne    fail_regs
        cmp     x24, #0x118
        b.ne    fail_regs
        cmp     x25, #0x119
        b.ne    fail_regs
        cmp     x26, #0x11a
        b.ne    fail_regs
        cmp     x27, #0x11b
        b.ne    fail_regs
        cmp     x28, #0x11c
        b.ne    fail_regs
        cmp     x29, #0x11d
        b.ne    fail_regs
        adr     x9, after1
        cmp     x30, x9
        b.ne    fail_regs
        adr     x1, m_regs
        bl      say
        // 2. an error: carry set, Darwin errno in x0
        mov     x0, #-1
        mov     x16, #6                   // close
        svc     #0x80
        b.cc    fail_errno
        cmp     x0, #9                    // EBADF
        b.ne    fail_errno
        adr     x1, m_errno
        bl      say
        // 3. the TSD base: set by the platform call, read with mrs TPIDRRO_EL0
        adr     x0, tsd
        mov     x3, #2
        mov     x16, #0x80000000
        svc     #0x80
        mrs     x5, tpidrro_el0
        adr     x6, tsd
        cmp     x5, x6
        b.ne    fail_tsd
        mrs     x7, tpidrro_el0           // and straight into a branch
        cbz     x7, fail_tsd
        adr     x1, m_tsd
        bl      say
        // 4. the CPU number
        mov     x8, #0x6ff
        mrs     x8, tpidr_el0
        cbnz    x8, fail_cpu
        adr     x1, m_cpu
        bl      say
        // 5. syscall(2)
        mov     x0, #20
        mov     x16, #0
        svc     #0x80
        b.cs    fail_ind
        cmp     x0, x23
        b.ne    fail_ind
        adr     x1, m_ind
        bl      say
        adr     x1, m_ok
        bl      say
        mov     x0, #0
        b       leave

fail_regs:  adr x1, m_fregs
            b   fail
fail_errno: adr x1, m_ferrno
            b   fail
fail_tsd:   adr x1, m_ftsd
            b   fail
fail_cpu:   adr x1, m_fcpu
            b   fail
fail_ind:   adr x1, m_find
fail:       bl  say
            mov x0, #2
leave:      mov x16, #1                   // exit
            svc #0x80
            brk #1

        .p2align 2
say:    mov     x2, #0                    // write(1, x1, strlen(x1))
1:      ldrb    w3, [x1, x2]
        cbz     w3, 2f
        add     x2, x2, #1
        b       1b
2:      mov     x0, #1
        mov     x16, #4
        svc     #0x80
        ret

        .p2align 4
tsd:    .quad   0, 0, 0, 0
m_regs:  .asciz "trap686 regs: getpid returns in x0, carry clear, x1-x17 and x19-x30 kept\n"
m_errno: .asciz "trap686 errno: close(-1) gives EBADF with carry set\n"
m_tsd:   .asciz "trap686 tsd: mrs TPIDRRO_EL0 reads the base the platform call set\n"
m_cpu:   .asciz "trap686 cpu: mrs TPIDR_EL0 reads 0\n"
m_ind:   .asciz "trap686 indirect: syscall(2) reaches getpid\n"
m_ok:    .asciz "trap686 ok\n"
m_fregs: .asciz "trap686 FAIL regs\n"
m_ferrno: .asciz "trap686 FAIL errno\n"
m_ftsd:  .asciz "trap686 FAIL tsd\n"
m_fcpu:  .asciz "trap686 FAIL cpu\n"
m_find:  .asciz "trap686 FAIL indirect\n"
