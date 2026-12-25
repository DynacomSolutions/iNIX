/* 15.814: deterministic host unit test for dxrun/ldra.h (LDRA[AB] rewrite and SIGILL fallback emulation). */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t u32;
typedef uint64_t u64;
typedef int64_t i64;

#include "ldra.h"

static u32 encode_ldra(int key_b, int imm10, int wb, u32 rn, u32 rt)
{
    u32 s = imm10 < 0 ? 1u : 0u;
    u32 imm9 = (u32)imm10 & 0x1ffu;
    return 0xf8200400u | ((u32)(key_b & 1) << 23) | (s << 22) | (imm9 << 12) | ((u32)(wb & 1) << 11) | ((rn & 31u) << 5) | (rt & 31u);
}

static void fail(const char *msg, u32 w, u32 got, u32 want)
{
    fprintf(stderr, "FAIL: %s (w=0x%08x got=0x%08x want=0x%08x)\n", msg, w, got, want);
    exit(1);
}

struct mock_mem {
    u64 expect_addr;
    u64 value;
    int fail_load;
    int calls;
};

static int mock_load64(u64 addr, u64 *out, void *ctx)
{
    struct mock_mem *m = ctx;
    m->calls++;
    if (m->fail_load) return 0;
    if (addr != m->expect_addr) {
        fprintf(stderr, "FAIL: load64 addr=0x%lx want=0x%lx\n", (unsigned long)addr, (unsigned long)m->expect_addr);
        exit(1);
    }
    *out = m->value;
    return 1;
}

static void test_non_ldra(void)
{
    static const u32 non_ldra[] = {
        0xd503201fu, /* nop */
        0xd4001001u, /* svc #0x80 */
        0xdac10000u, /* pacia x0, x0 */
        0xf8400000u, /* ldur x0, [x0, #0] */
        0xf8400c00u, /* ldr x0, [x0, #0]! */
        0xf9400000u, /* ldr x0, [x0, #0] */
        0xf8606800u, /* ldr x0, [x0, x0] */
        0xf8206800u, /* str x0, [x0, x0] */
        0xf8200000u, /* ldadd x0, x0, [x0] */
        0xf8208000u, /* swp x0, x0, [x0] */
        0xf8a00800u, /* prfm register */
    };
    for (size_t i = 0; i < sizeof non_ldra / sizeof non_ldra[0]; i++) {
        if (dx_is_ldra(non_ldra[i])) fail("non-LDRA matched dx_is_ldra", non_ldra[i], 1, 0);
    }
}

static void test_rewrite_exhaustive(void)
{
    static const u32 regs_sample[][2] = {
        { 0, 0 }, { 1, 2 }, { 15, 16 }, { 29, 30 }, { 31, 0 }, { 5, 31 }, { 31, 31 },
    };
    int n_rewritten_wb = 0, n_rewritten_pos = 0, n_rewritten_neg = 0, n_kept = 0;

    for (size_t ri = 0; ri < sizeof regs_sample / sizeof regs_sample[0]; ri++) {
        u32 rn = regs_sample[ri][0], rt = regs_sample[ri][1];
        u32 rr = (rn << 5) | rt;
        for (int key_b = 0; key_b <= 1; key_b++) {
            for (int wb = 0; wb <= 1; wb++) {
                for (int imm = -512; imm <= 511; imm++) {
                    int off = imm * 8;
                    u32 w = encode_ldra(key_b, imm, wb, rn, rt);
                    if (!dx_is_ldra(w)) fail("LDRA rejected by dx_is_ldra", w, 0, 1);
                    if (dx_ldra_offset(w) != off) fail("wrong dx_ldra_offset", w, (u32)dx_ldra_offset(w), (u32)off);

                    u32 got = dx_unpac_ldra(w);
                    u32 want;
                    if (wb && off >= -256 && off <= 255) {
                        want = 0xf8400c00u | (((u32)off & 0x1ffu) << 12) | rr;
                        n_rewritten_wb++;
                    } else if (!wb && off >= 0) {
                        want = 0xf9400000u | ((u32)(off / 8) << 10) | rr;
                        n_rewritten_pos++;
                    } else if (!wb && off >= -256) {
                        want = 0xf8400000u | (((u32)off & 0x1ffu) << 12) | rr;
                        n_rewritten_neg++;
                    } else {
                        want = w;
                        n_kept++;
                    }
                    if (got != want) fail("unexpected dx_unpac_ldra result", w, got, want);
                }
            }
        }
    }
    if (!n_rewritten_wb || !n_rewritten_pos || !n_rewritten_neg || !n_kept) {
        fprintf(stderr, "FAIL: missing coverage bucket (%d %d %d %d)\n", n_rewritten_wb, n_rewritten_pos, n_rewritten_neg, n_kept);
        exit(1);
    }
    /* Explicit regression check for ShaderCompileWorker's exact failure: offset -3984 (imm -498), wb=1. */
    for (int key_b = 0; key_b <= 1; key_b++) {
        u32 w = encode_ldra(key_b, -498, 1, 20, 8);
        if (dx_ldra_offset(w) != -3984) fail("ShaderCompileWorker offset decode", w, (u32)dx_ldra_offset(w), (u32)-3984);
        if (dx_unpac_ldra(w) != w) fail("ShaderCompileWorker LDRA must stay unchanged", w, dx_unpac_ldra(w), w);
    }
}

static void check_emulate_case(int key_b, int imm10, int wb, u32 rn, u32 rt)
{
    u64 regs[31], orig[31];
    for (int i = 0; i < 31; i++) regs[i] = orig[i] = 0x100000000ul + (u64)i * 0x10000ul;
    u64 sp = 0x700000000000ul, orig_sp = sp;
    u64 pc = 0x100004000ul;
    u64 base = rn == 31u ? sp : regs[rn];
    u64 expected_addr = base + (u64)((i64)imm10 * 8);
    struct mock_mem mem = { .expect_addr = expected_addr, .value = 0xdeadbeefcafebabeul ^ ((u64)imm10 << 8) ^ rt };

    u32 w = encode_ldra(key_b, imm10, wb, rn, rt);
    u64 fault_addr = 0x5555555555555555ul;
    int rc = dx_emulate_ldra(w, regs, &sp, &pc, mock_load64, &mem, &fault_addr);
    if (rc != 1 || mem.calls != 1 || fault_addr != 0x5555555555555555ul) {
        fprintf(stderr, "FAIL: emulate rc=%d calls=%d fault_addr=0x%lx for w=0x%08x\n",
                rc, mem.calls, (unsigned long)fault_addr, w);
        exit(1);
    }
    if (pc != 0x100004004ul) {
        fprintf(stderr, "FAIL: pc=0x%lx want 0x100004004\n", (unsigned long)pc);
        exit(1);
    }
    u64 want_sp = (wb && rn == 31u) ? expected_addr : orig_sp;
    if (sp != want_sp) {
        fprintf(stderr, "FAIL: sp=0x%lx want=0x%lx (rn=%u rt=%u wb=%d)\n", (unsigned long)sp, (unsigned long)want_sp, rn, rt, wb);
        exit(1);
    }
    for (u32 i = 0; i < 31; i++) {
        u64 want = orig[i];
        if (wb && rn == i) want = expected_addr;
        if (rt == i) want = mem.value;
        if (regs[i] != want) {
            fprintf(stderr, "FAIL: x%u=0x%lx want=0x%lx (rn=%u rt=%u wb=%d imm=%d)\n",
                    i, (unsigned long)regs[i], (unsigned long)want, rn, rt, wb, imm10);
            exit(1);
        }
    }
}

static void check_emulate_fault(int key_b, int imm10, int wb, u32 rn, u32 rt)
{
    u64 regs[31], orig[31];
    for (int i = 0; i < 31; i++) regs[i] = orig[i] = 0x200000000ul + (u64)i * 0x10000ul;
    u64 sp = 0x700000001000ul, orig_sp = sp;
    u64 pc = 0x100008000ul, orig_pc = pc;
    u64 base = rn == 31u ? sp : regs[rn];
    u64 expected_addr = base + (u64)((i64)imm10 * 8);
    u32 w = encode_ldra(key_b, imm10, wb, rn, rt);

    struct mock_mem mem = { .fail_load = 1 };
    u64 fault_addr = 0xaaaaaaaaaaaaaaaaul;
    int rc = dx_emulate_ldra(w, regs, &sp, &pc, mock_load64, &mem, &fault_addr);
    if (rc != -1 || mem.calls != 1 || fault_addr != expected_addr
        || sp != orig_sp || pc != orig_pc || memcmp(regs, orig, sizeof regs) != 0) {
        fprintf(stderr, "FAIL: fault case rc=%d calls=%d fault_addr=0x%lx want=0x%lx (rn=%u rt=%u wb=%d imm=%d)\n",
                rc, mem.calls, (unsigned long)fault_addr, (unsigned long)expected_addr, rn, rt, wb, imm10);
        exit(1);
    }

    /* Optional fault_addr == NULL must also succeed in returning -1 without mutating state. */
    mem.calls = 0;
    rc = dx_emulate_ldra(w, regs, &sp, &pc, mock_load64, &mem, NULL);
    if (rc != -1 || mem.calls != 1 || sp != orig_sp || pc != orig_pc || memcmp(regs, orig, sizeof regs) != 0) {
        fprintf(stderr, "FAIL: fault case (NULL fault_addr) rc=%d calls=%d (rn=%u rt=%u wb=%d imm=%d)\n",
                rc, mem.calls, rn, rt, wb, imm10);
        exit(1);
    }
}

static void test_emulate(void)
{
    /* ShaderCompileWorker case: LDRAA/LDRAB at offset -3984 (imm -498), wb=1 and wb=0 */
    check_emulate_case(0, -498, 1, 20, 8);
    check_emulate_case(1, -498, 1, 20, 8);
    check_emulate_case(0, -498, 0, 20, 8);
    check_emulate_case(1, -498, 0, 20, 8);

    /* Boundary offsets: -4096 (-512), -264 (-33), -256 (-32), 0, +248 (+31), +256 (+32), +4088 (+511) */
    static const int imms[] = { -512, -498, -33, -32, -1, 0, 31, 32, 511 };
    for (size_t i = 0; i < sizeof imms / sizeof imms[0]; i++) {
        for (int key_b = 0; key_b <= 1; key_b++) {
            for (int wb = 0; wb <= 1; wb++) {
                check_emulate_case(key_b, imms[i], wb, 2, 7);
                check_emulate_case(key_b, imms[i], wb, 31, 9);  /* Rn = SP */
                check_emulate_case(key_b, imms[i], wb, 4, 31);  /* Rt = XZR */
                check_emulate_case(key_b, imms[i], wb, 31, 31); /* Rn = SP, Rt = XZR */
                check_emulate_case(key_b, imms[i], wb, 5, 5);   /* Rt == Rn */
            }
        }
    }

    /* Non-LDRA must return 0 and touch nothing. */
    u64 regs[31], orig[31];
    for (int i = 0; i < 31; i++) regs[i] = orig[i] = 0x200000000ul + (u64)i;
    u64 sp = 0x700000001000ul, pc = 0x100008000ul, fault_addr = 0x5555555555555555ul;
    struct mock_mem mem = { .expect_addr = 0, .value = 0 };
    if (dx_emulate_ldra(0xd503201fu, regs, &sp, &pc, mock_load64, &mem, &fault_addr) != 0
        || mem.calls != 0 || pc != 0x100008000ul || fault_addr != 0x5555555555555555ul) {
        fprintf(stderr, "FAIL: non-LDRA emulated\n");
        exit(1);
    }

    /* Faulting loads must return -1, populate fault_addr, and leave Rn, Rt, sp, and pc unchanged. */
    static const int fault_imms[] = { -512, -498, -1, 0, 32, 511 };
    for (size_t i = 0; i < sizeof fault_imms / sizeof fault_imms[0]; i++) {
        for (int key_b = 0; key_b <= 1; key_b++) {
            for (int wb = 0; wb <= 1; wb++) {
                check_emulate_fault(key_b, fault_imms[i], wb, 20, 8);  /* Rn < 31 */
                check_emulate_fault(key_b, fault_imms[i], wb, 31, 8);  /* Rn == 31 (SP) */
                check_emulate_fault(key_b, fault_imms[i], wb, 31, 31); /* Rn == SP, Rt == XZR */
            }
        }
    }
}

int main(void)
{
    test_non_ldra();
    test_rewrite_exhaustive();
    test_emulate();
    printf("ldra814_test: ok (exhaustive 28672 LDRA rewrite cases + emulation cases passed)\n");
    return 0;
}
