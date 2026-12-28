// Freestanding ARM64. No SDK, libc, Darwin root or shared cache is needed.
// arm64_benchmark.py wraps the Mach-O text and decodes the binary replies.
.text
.globl _start
_start:
    sub sp, sp, #96
#ifdef CACHE_PROBE
    // Run the clock reads inside a private, file-backed dyld subcache.
    adr x0, 7f
    mov x1, #0
    mov x16, #5                 // open
    svc #0x80
    b.cs 9f
    mov x4, x0
    mov x0, #0
    mov x1, #0x40000
    mov x2, #5                  // PROT_READ | PROT_EXEC
    mov x3, #2                  // MAP_PRIVATE
    mov x5, #0
    mov x16, #197               // mmap
    svc #0x80
    b.cs 9f
    add x20, x0, #0x8000
    mov x16, #-3
    svc #0x80
    str x0, [sp]
    blr x20
    stp x0, x1, [sp, #8]
    mov x16, #-3
    svc #0x80
    str x0, [sp, #24]
    ldp w8, w9, [x20, #12]
    stp w8, w9, [sp, #32]
    mov x2, #40
    b 6f
7:  .asciz "/dyld_shared_cache_arm64e.01"
    .p2align 2
6:
#elif defined(CLOCK_PROBE)
    // Check the timebase, both commpage switches and the hardware counter
    // as seen by inline assembly. These exercise separate dxrun paths.
    mov x0, sp
    mov x16, #-89               // mach_timebase_info
    svc #0x80
    cbnz x0, 9f
    mov x8, #0xfffffc000        // _COMM_PAGE_START_ADDRESS
    ldrh w9, [x8, #0x90]
    str x9, [sp, #8]
    mrs x20, cntfrq_el0
    str x20, [sp, #16]
    mov x16, #-3                // mach_absolute_time
    svc #0x80
    str x0, [sp, #24]
    mov x16, #-4                // mach_continuous_time
    svc #0x80
    str x0, [sp, #32]
    isb
    mrs x19, cntvct_el0
    str x19, [sp, #40]
    mrs xzr, cntfrq_el0         // A discarded result must not overwrite SP
    cbnz w9, 1f                 // The direct path need not support FEAT_ECV
    mrs x21, S3_3_C14_C0_6      // CNTVCTSS_EL0 on the scaled path
    cmp x21, x19
    b.lo 9f
    mrs x22, cntvct_el0
    cmp x21, x22
    b.hi 9f
1:
    mov x10, #(2400000 & 65535) // 2,400,000 ticks (100 ms)
    movk x10, #(2400000 >> 16), lsl #16
    add x0, x19, x10
    mov x16, #-90               // mach_wait_until
    svc #0x80
    cbnz x0, 9f
    isb
    mrs x24, cntvct_el0
    str x24, [sp, #48]
    mov x16, #-4
    svc #0x80
    str x0, [sp, #56]
    mov x16, #-3
    svc #0x80
    str x0, [sp, #64]
    mov x2, #72
#elif defined(KQUEUE_PROBE)
    mov x16, #362               // kqueue()
    svc #0x80
    b.cs 9f
    // Register and wait for one EVFILT_TIMER in a single kevent call.
    // One 32-byte Darwin kevent serves as both change and result.
    mov x8, #1
    str x8, [sp]
    mov w8, #-7                 // EVFILT_TIMER
    strh w8, [sp, #8]
    mov w8, #0x11               // EV_ADD | EV_ONESHOT
    strh w8, [sp, #10]
    str xzr, [sp, #24]
    isb
    mrs x19, cntvct_el0
#ifdef ABSOLUTE
    mov w8, #0x108              // NOTE_ABSOLUTE | NOTE_MACHTIME
    mov x9, #(2400000 & 65535)
    movk x9, #(2400000 >> 16), lsl #16
    add x9, x19, x9
#else
    mov w8, #4                  // NOTE_NSECONDS
    mov x9, #(100000000 & 65535)
    movk x9, #(100000000 >> 16), lsl #16
#endif
    str w8, [sp, #12]
    str x9, [sp, #16]
    mov x1, sp
    mov x2, #1
    mov x3, sp
    mov x4, #1
    mov x5, #0
    mov x16, #363               // kevent(kq, &change, 1, &result, 1, NULL)
    svc #0x80
    b.cs 9f
    isb
    mrs x20, cntvct_el0
    cmp x0, #1
    b.ne 9f
    ldrh w8, [sp, #10]
    tbnz w8, #14, 9f            // EV_ERROR
    ldr x8, [sp, #16]
    cmp x8, #1                  // one expiration
    b.ne 9f
    stp x19, x20, [sp]
    mov x2, #16
#else
    // Exactly the same dependent integer loop for ELF and Mach-O.
    // Keep the syscall and clock-read overhead outside that loop.
    movz x12, #(ITERATIONS & 65535)
    movk x12, #((ITERATIONS >> 16) & 65535), lsl #16
    mov x11, #1
    mov x10, #257
    mrs x20, cntfrq_el0
    isb
    mrs x21, cntvct_el0
1:
    madd x11, x11, x10, x12
    eor x11, x11, x11, lsr #13
    subs x12, x12, #1
    b.ne 1b
    isb
    mrs x22, cntvct_el0
    sub x22, x22, x21
    stp x20, x22, [sp]
    str x11, [sp, #16]
    mov x2, #24
#endif
    mov x0, #1
    mov x1, sp
#ifdef __APPLE__
    mov x16, #4                 // write
    svc #0x80
    cmp x0, x2
    cset x0, ne
    b 8f
9:
    mov x0, #2
8:
    mov x16, #1                 // exit
    svc #0x80
#else
    mov x8, #64                 // write
    svc #0
    cmp x0, x2
    cset x0, ne
    mov x8, #93                 // exit
    svc #0
#endif
