/* SPDX-License-Identifier: GPL-2.0-only */
/* dxtrap: a qemu-user TCG plugin that lets dxrun serve Darwin system calls and thread-pointer reads at run time,
 * so that no Darwin code has to be rewritten (10.INIX-686).
 *
 * Without it, dxrun relies on rewritten code: every `svc #0x80` of the shared cache, dyld and the program becomes
 * `brk #0x7dd`, and every `mrs Xt, TPIDRRO_EL0` / `mrs Xt, TPIDR_EL0` becomes `mrs Xt, TPIDR_EL0` / `mov Xt, #0`
 * (mkroot.py patch, macho.c dx_patch_text). With DXRUN_NOPATCH=1 dxrun rewrites nothing, and this plugin gives the
 * unchanged instructions the meaning the rewrite gave them:
 *
 *  - System calls. Any `svc` whose address lies outside dxrun's own image (and outside the guest vDSO) is Darwin's.
 *    The plugin's syscall filter skips it as a Linux call, keeps x0, puts the return address in x18 (Darwin's
 *    platform register, which Darwin user code does not use) and moves pc to dxrun's trampoline: two `brk #0x7dd`.
 *    dxrun's SIGTRAP handler (trap.c) sees the trampoline, takes the return address from x18, and serves the call
 *    exactly as it serves a rewritten one. Nothing reads or decodes the instruction: the address is the test.
 *  - Thread pointer. TPIDRRO_EL0 is read-only at EL0 and qemu's plugin API cannot write it, so the plugin
 *    recognises the two `mrs` encodings while qemu translates a block of Darwin code and fixes the destination
 *    register just after the instruction ran: TPIDRRO_EL0 reads give TPIDR_EL0 (which dxrun sets to the Darwin TSD
 *    base, trap.c platform call 2), TPIDR_EL0 reads give 0 (Darwin keeps the CPU number there). The fix runs as a
 *    callback before the next instruction of the block; for an `mrs` that ends a block the callback replaces the
 *    instruction itself (sets the register, then pc + 4).
 *
 * The plugin changes no memory. It never stores, prints or reports an instruction it sees.
 *
 * Registration: dxrun makes Linux system call DXTRAP_NR with x0 = DXTRAP_MAGIC, x1 = trampoline, x2/x3 = its image
 * [start, end), x4/x5 = the vDSO [start, end) (0 if none). The plugin answers DXTRAP_ACK; stock qemu answers -ENOSYS,
 * so dxrun can refuse to start without the plugin. Before registration the plugin does nothing.
 *
 * Build: scripts/darwinuser/dxtrap/build.sh OUT.so (host cc, qemu-plugin.h of qemu 11.0 or 11.1, plugin API version 6 or 7, glib).
 * 10.INIX-701: API 7 (qemu 11.1) drops the plugin id from the vCPU callbacks and adds a userdata pointer to each; DXCB_* below
 * give one source for both.
 * Run: qemu-aarch64 -cpu neoverse-n2,pauth-impdef=on -plugin OUT.so dxrun ... (scripts/darwinuser/run.sh with DXTRAP=OUT.so). */
#include <qemu-plugin.h>
#include <glib.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdatomic.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
#if QEMU_PLUGIN_VERSION >= 7
#define DXCB_INIT(f) static void f(unsigned int vcpu, void *userdata_)
#define DXCB_SYSRET int64_t
#define DXCB_SYSCALL(f) static bool f(unsigned int vcpu, int64_t num, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5, \
                                      uint64_t a6, uint64_t a7, uint64_t a8, int64_t *sysret, void *userdata_)
#define DXCB_TB(f) static void f(struct qemu_plugin_tb *tb, void *userdata_)
#define DXCB_EXIT(f) static void f(void *p)
#define DXCB_REG(fn, id, cb) fn(id, cb, NULL)
#else
#define DXCB_INIT(f) static void f(qemu_plugin_id_t id, unsigned int vcpu)
#define DXCB_SYSRET uint64_t
#define DXCB_SYSCALL(f) static bool f(qemu_plugin_id_t id, unsigned int vcpu, int64_t num, uint64_t a1, uint64_t a2, uint64_t a3, \
                                      uint64_t a4, uint64_t a5, uint64_t a6, uint64_t a7, uint64_t a8, uint64_t *sysret)
#define DXCB_TB(f) static void f(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
#define DXCB_EXIT(f) static void f(qemu_plugin_id_t id, void *p)
#define DXCB_REG(fn, id, cb) fn(id, cb)
#endif

#define DXTRAP_NR 0x7dd0
#define DXTRAP_MAGIC 0x3638365041525444ull /* "DTRAP686" */
#define DXTRAP_ACK 0x6b63615041525444ull   /* "DTRAPack" */

static atomic_int registered;
static uint64_t tramp, dx_lo, dx_hi, vdso_lo, vdso_hi;
static struct qemu_plugin_register *r_pc, *r_x18, *r_tpidr, *r_x[31];
static atomic_ulong n_svc, n_mrs, n_mrs_tail;
static int verbose;
static int have_regs;            /* handles are opaque and may be NULL (x0), so found ones are counted here */

static int darwin_pc(uint64_t a)
{
    if (a >= dx_lo && a < dx_hi) return 0;
    if (vdso_hi && a >= vdso_lo && a < vdso_hi) return 0;
    return 1;
}

static uint64_t rd(struct qemu_plugin_register *r)
{
    uint64_t v = 0;
    GByteArray *b = g_byte_array_sized_new(16);
    if (qemu_plugin_read_register(r, b) && b->len >= 8) memcpy(&v, b->data, 8);
    g_byte_array_free(b, TRUE);
    return v;
}

static void wr(struct qemu_plugin_register *r, uint64_t v)
{
    GByteArray *b = g_byte_array_sized_new(8);
    g_byte_array_append(b, (const guint8 *)&v, 8);
    if (!qemu_plugin_write_register(r, b)) { fprintf(stderr, "dxtrap: register write failed\n"); abort(); }
    g_byte_array_free(b, TRUE);
}

DXCB_INIT(find_regs)
{
    (void)vcpu;
    if (have_regs) return;
    unsigned found = 0; int x30 = 0;
    GArray *a = qemu_plugin_get_registers();
    for (guint i = 0; i < a->len; i++) {
        qemu_plugin_reg_descriptor *d = &g_array_index(a, qemu_plugin_reg_descriptor, i);
        if (!strcmp(d->name, "pc")) { r_pc = d->handle; found |= 1u << 31; }
        else if (!strcmp(d->name, "tpidr")) { r_tpidr = d->handle; found |= 1u << 30; }
        else if (d->name[0] == 'x' && d->name[1] >= '0' && d->name[1] <= '9') {
            int n = atoi(d->name + 1);
            if (n >= 0 && n < 30 && !strncmp(d->feature, "org.gnu.gdb.aarch64.core", 24)) { r_x[n] = d->handle; found |= 1u << n; }
            else if (n == 30 && !strncmp(d->feature, "org.gnu.gdb.aarch64.core", 24)) { r_x[n] = d->handle; x30 = 1; }
        }
    }
    r_x18 = r_x[18];
    g_array_free(a, TRUE);
    if (found != 0xffffffffu || !x30) { fprintf(stderr, "dxtrap: registers missing (found 0x%x)\n", found); abort(); }
    have_regs = 1;
}

DXCB_SYSCALL(on_syscall)
{
    (void)vcpu; (void)a7; (void)a8;
    if (num == DXTRAP_NR && a1 == DXTRAP_MAGIC) {
        tramp = a2; dx_lo = a3; dx_hi = a4; vdso_lo = a5; vdso_hi = a6;
        atomic_store(&registered, 1);
        if (verbose) fprintf(stderr, "dxtrap: registered trampoline 0x%lx image 0x%lx-0x%lx vdso 0x%lx-0x%lx\n",
                             (unsigned long)tramp, (unsigned long)dx_lo, (unsigned long)dx_hi, (unsigned long)vdso_lo, (unsigned long)vdso_hi);
        *sysret = (DXCB_SYSRET)DXTRAP_ACK;
        return true;
    }
    if (!atomic_load_explicit(&registered, memory_order_relaxed)) return false;
    uint64_t pc = rd(r_pc); /* the exception return address: the instruction after the svc */
    if (!darwin_pc(pc - 4)) return false;
    atomic_fetch_add_explicit(&n_svc, 1, memory_order_relaxed);
    wr(r_x18, pc);
    *sysret = (DXCB_SYSRET)a1;
    qemu_plugin_set_pc(tramp + 4); /* does not return: the call is skipped and x0 keeps the caller's value */
}

/* udata of a fix-up: bits 0-4 the destination register, bit 8 set for TPIDRRO_EL0 (else TPIDR_EL0), bits 16+ unused */
static void fix_after(unsigned int vcpu, void *udata)
{
    (void)vcpu;
    uintptr_t u = (uintptr_t)udata;
    int t = (int)(u & 31);
    atomic_fetch_add_explicit(&n_mrs, 1, memory_order_relaxed);
    wr(r_x[t], (u & 0x100) ? rd(r_tpidr) : 0);
}

struct tail { uint64_t next; int t, ro; };

static void fix_tail(unsigned int vcpu, void *udata)
{
    (void)vcpu;
    struct tail *f = udata;
    atomic_fetch_add_explicit(&n_mrs_tail, 1, memory_order_relaxed);
    wr(r_x[f->t], f->ro ? rd(r_tpidr) : 0);
    qemu_plugin_set_pc(f->next);
}

DXCB_TB(on_tb)
{
    if (!atomic_load_explicit(&registered, memory_order_relaxed)) return;
    size_t n = qemu_plugin_tb_n_insns(tb);
    for (size_t i = 0; i < n; i++) {
        struct qemu_plugin_insn *in = qemu_plugin_tb_get_insn(tb, i);
        uint64_t va = qemu_plugin_insn_vaddr(in);
        if (!darwin_pc(va) || qemu_plugin_insn_size(in) != 4) continue;
        uint32_t w;
        if (qemu_plugin_insn_data(in, &w, 4) != 4) continue;
        int ro;
        if ((w & ~0x1fu) == 0xd53bd060u) ro = 1;        /* mrs Xt, TPIDRRO_EL0 */
        else if ((w & ~0x1fu) == 0xd53bd040u) ro = 0;   /* mrs Xt, TPIDR_EL0 */
        else continue;
        int t = (int)(w & 31);
        if (t == 31) continue;                           /* xzr: nothing to fix */
        if (i + 1 < n) {
            qemu_plugin_register_vcpu_insn_exec_cb(qemu_plugin_tb_get_insn(tb, i + 1), fix_after, QEMU_PLUGIN_CB_RW_REGS,
                                                   (void *)(uintptr_t)(t | (ro ? 0x100 : 0)));
        } else {
            struct tail *f = g_new0(struct tail, 1);     /* one per translation of a block ending in mrs: few, kept */
            f->next = va + 4; f->t = t; f->ro = ro;
            qemu_plugin_register_vcpu_insn_exec_cb(in, fix_tail, QEMU_PLUGIN_CB_RW_REGS, f);
        }
    }
}

DXCB_EXIT(at_exit)
{
    (void)p;
    if (verbose) fprintf(stderr, "dxtrap: %lu Darwin svc, %lu mrs fixed after, %lu mrs replaced at a block end\n",
                         (unsigned long)n_svc, (unsigned long)n_mrs, (unsigned long)n_mrs_tail);
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id, const qemu_info_t *info, int argc, char **argv)
{
    if (info->system_emulation || strcmp(info->target_name, "aarch64")) {
        fprintf(stderr, "dxtrap: needs qemu-aarch64 user mode\n");
        return -1;
    }
    for (int i = 0; i < argc; i++) if (!strcmp(argv[i], "verbose=on")) verbose = 1;
    DXCB_REG(qemu_plugin_register_vcpu_init_cb, id, find_regs);
    DXCB_REG(qemu_plugin_register_vcpu_syscall_filter_cb, id, on_syscall);
    DXCB_REG(qemu_plugin_register_vcpu_tb_trans_cb, id, on_tb);
    qemu_plugin_register_atexit_cb(id, at_exit, NULL);
    return 0;
}
