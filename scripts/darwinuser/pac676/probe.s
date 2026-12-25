// 10.INIX-676: an arm64e pointer-authentication probe, written for this row (no Apple code). A static Darwin executable: no dyld, no
// shared cache, raw BSD calls (write = 4, exit = 1, svc #0x80). scripts/darwinuser/pac676.py assembles it with llvm-mc and wraps the
// text into an MH_EXECUTE with LC_UNIXTHREAD.
//   probe            sign, strip, authenticate, blraa, braa, retab, pacga, ldraa: prints one line per check, then "pac676 ok", exit 0
//   probe x          a wrong modifier: blraa must fault; if it returns, prints "pac676 tamper NOT caught", exit 3
//   probe x y        a return address signed for one sp and authenticated for another: retab must fault; else exit 4
// With the keys disabled (dxrun's default unpac rewrite) every check of the first form fails at "sign", and both tamper forms survive.
        .text
        .globl  _start
        .p2align 2
_start:
        ldr     x22, [sp]                 // argc
        adr     x19, fn                   // the raw pointer
        mov     x20, #0x676               // the modifier
        cmp     x22, #2
        b.eq    tamper_call
        cmp     x22, #3
        b.eq    tamper_ret

        // 1. PACIA puts a code in the high bits: the signed pointer differs from the raw one
        mov     x21, x19
        pacia   x21, x20
        cmp     x21, x19
        b.eq    fail_sign
        adr     x1, m_sign
        bl      say
        // 2. XPACI strips it back to the raw pointer
        mov     x0, x21
        xpaci   x0
        cmp     x0, x19
        b.ne    fail_strip
        adr     x1, m_strip
        bl      say
        // 3. AUTIA with the right modifier gives the raw pointer
        mov     x0, x21
        autia   x0, x20
        cmp     x0, x19
        b.ne    fail_auth
        adr     x1, m_auth
        bl      say
        // 4. BLRAA with the right modifier calls fn, whose PACIBSP/RETAB return works
        blraa   x21, x20
        // 5. a different modifier gives a different code
        mov     x23, x19
        mov     x24, #0x677
        pacia   x23, x24
        cmp     x23, x21
        b.eq    fail_mod
        adr     x1, m_mod
        bl      say
        // 6. PACGA: a generic code that depends on the modifier
        pacga   x3, x19, x20
        pacga   x4, x19, x24
        cmp     x3, x4
        b.eq    fail_ga
        adr     x1, m_ga
        bl      say
        // 7. LDRAA: a data pointer signed with DA and a zero modifier, loaded through
        adr     x5, word
        pacdza  x5
        adr     x6, word
        cmp     x5, x6
        b.eq    fail_ld
        ldraa   x7, [x5]
        ldr     x8, word
        cmp     x7, x8
        b.ne    fail_ld
        adr     x1, m_ld
        bl      say
        adr     x1, m_ok
        bl      say
        mov     x0, #0
        b       leave

tamper_call:
        adr     x1, m_tc
        bl      say
        mov     x21, x19
        pacia   x21, x20
        add     x24, x20, #1
        blraa   x21, x24                  // wrong modifier: must not reach fn
        adr     x1, m_tcno
        bl      say
        mov     x0, #3
        b       leave

tamper_ret:
        adr     x1, m_tr
        bl      say
        bl      badret                    // returns through a code made for another sp
        adr     x1, m_trno
        bl      say
        mov     x0, #4
        b       leave

fail_sign:  adr x1, m_fsign
            b   fail
fail_strip: adr x1, m_fstrip
            b   fail
fail_auth:  adr x1, m_fauth
            b   fail
fail_mod:   adr x1, m_fmod
            b   fail
fail_ga:    adr x1, m_fga
            b   fail
fail_ld:    adr x1, m_fld
fail:       bl  say
            mov x0, #2
leave:      mov x16, #1                   // exit
            svc #0x80
            brk #1

        .p2align 2
fn:     pacibsp                           // sign lr with sp (B key)
        stp     x29, x30, [sp, #-16]!
        adr     x1, m_call
        bl      say
        ldp     x29, x30, [sp], #16
        retab

        .p2align 2
badret: pacibsp                           // signs lr for this sp
        sub     sp, sp, #16               // then returns with another
        retab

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

        .p2align 3
word:   .quad   0x6766766766766760
m_sign:  .asciz "pac676 sign: signed pointer differs from raw\n"
m_strip: .asciz "pac676 strip: xpaci gives the raw pointer\n"
m_auth:  .asciz "pac676 auth: autia with the right modifier gives the raw pointer\n"
m_call:  .asciz "pac676 call: blraa reached fn, retab returns\n"
m_mod:   .asciz "pac676 modifier: another modifier gives another code\n"
m_ga:    .asciz "pac676 pacga: the generic code depends on the modifier\n"
m_ld:    .asciz "pac676 ldraa: load through a DA-signed pointer\n"
m_ok:    .asciz "pac676 ok\n"
m_tc:    .asciz "pac676 tamper call: blraa with a wrong modifier\n"
m_tcno:  .asciz "pac676 tamper NOT caught\n"
m_tr:    .asciz "pac676 tamper return: retab with another sp\n"
m_trno:  .asciz "pac676 tamper return NOT caught\n"
m_fsign: .asciz "pac676 FAIL sign: pacia left the pointer unchanged (no keys)\n"
m_fstrip: .asciz "pac676 FAIL strip\n"
m_fauth: .asciz "pac676 FAIL auth\n"
m_fmod:  .asciz "pac676 FAIL modifier\n"
m_fga:   .asciz "pac676 FAIL pacga\n"
m_fld:   .asciz "pac676 FAIL ldraa\n"
