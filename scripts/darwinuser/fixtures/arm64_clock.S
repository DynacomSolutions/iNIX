// Freestanding ARM64. No SDK, libc, Darwin root or shared cache is needed.
// arm64_benchmark.py wraps the Mach-O text and decodes the binary replies.
.text
.globl _start
_start:
    sub sp, sp, #96
#ifdef CLOCK_PROBE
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
    mov x10, #(2400000 & 65535)            // 2,400,000 ticks (100 ms)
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
