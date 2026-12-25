/* 10.INIX-783: the mach_vm deferred reclamation ring (MIG mach_vm 4822 and its neighbours, and the
 * mach_vm_reclaim_update_kernel_accounting trap), which libmalloc's xzm sets up at start-up: under dxrun 4822 was MIG_BAD_ID and each
 * program whose stderr is a terminal printed "xzm: failed to initialize deferred reclamation buffer".
 * Raw MIG messages (no private prototypes): the request libmalloc sends is header + NDR + u32 initial_capacity + u32 max_capacity
 * (dxrun trace: 0x3f8, 0x4003f8). Every reply is printed as words after its header, so its layout is on record.
 *   reclaim783            the calling task only (libmalloc's ring is already there)
 *   reclaim783 child      also a child spawned suspended (no ring yet: its libmalloc has not run), through task_for_pid (root)
 * Lines start with "rc783: "; addresses are given as facts (page aligned, offsets), never as values. */
#include <mach/mach.h>
#include <mach/mach_traps.h>
#include <mach/vm_map.h>
#include <dlfcn.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static uint64_t ring_addr;
/* the accounting trap: in the macOS SDK's libsystem_kernel, not in the simulator SDK's stubs; looked up at run time */
static mach_error_t acct783(mach_port_t t, uint64_t *br, uint64_t *dl)
{
    static mach_error_t (*f)(mach_port_name_t, uint64_t *, uint64_t *);
    if (!f) f = (mach_error_t (*)(mach_port_name_t, uint64_t *, uint64_t *))dlsym(RTLD_DEFAULT, "mach_vm_reclaim_update_kernel_accounting_trap");
    return f ? f(t, br, dl) : (mach_error_t)-1;
}

/* one MIG request: header, NDR, nw body words; prints the reply's id, size and body words (an address-looking u64 as a fact) */
static kern_return_t mig(const char *tag, mach_port_t task, int id, const uint32_t *body, int nw, uint32_t *rw, int *rn)
{
    /* one buffer for the request and the reply (a send-and-receive mach_msg) */
    union { struct { mach_msg_header_t h; NDR_record_t ndr; uint32_t b[16]; } rq; struct { mach_msg_header_t h; uint32_t w[64]; } rp; } u;
#define rq u.rq
#define rp u.rp
    memset(&u, 0, sizeof u);
    mach_port_t reply = mig_get_reply_port();
    rq.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
    rq.h.msgh_size = (mach_msg_size_t)(sizeof rq.h + sizeof rq.ndr + 4 * nw);
    rq.h.msgh_remote_port = task; rq.h.msgh_local_port = reply; rq.h.msgh_id = id;
    rq.ndr = NDR_record;
    memcpy(rq.b, body, 4 * nw);
    kern_return_t kr = mach_msg(&rq.h, MACH_SEND_MSG | MACH_RCV_MSG | MACH_RCV_TIMEOUT, rq.h.msgh_size, sizeof u, reply, 5000, MACH_PORT_NULL);
    if (kr) { printf("rc783: %s: mach_msg kr 0x%x\n", tag, kr); return kr; }
    int n = (int)(rp.h.msgh_size - sizeof rp.h) / 4;
    char b[512] = ""; int o = 0;
    for (int i = 0; i < n && i < 32; i++) o += snprintf(b + o, sizeof b - o, " %08x", rp.w[i]);
    /* words 0-1 are the NDR, 2 the return code; a later 8-byte value inside the ring's range is shown as "ADDR" */
    printf("rc783: %s: reply id %d size %u words%s\n", tag, rp.h.msgh_id, rp.h.msgh_size, b);
    if (rw) { memcpy(rw, rp.w, 4 * (n < 64 ? n : 64)); *rn = n; }
    return n >= 3 ? (kern_return_t)rp.w[2] : -1;
#undef rq
#undef rp
}

static void region(const char *tag, mach_port_t task, uint64_t a)
{
    vm_address_t ra = a; vm_size_t rs = 0; vm_region_extended_info_data_t ei; mach_msg_type_number_t c = VM_REGION_EXTENDED_INFO_COUNT; mach_port_t on;
    kern_return_t kr = vm_region_64(task, &ra, &rs, VM_REGION_EXTENDED_INFO, (vm_region_info_t)&ei, &c, &on);
    vm_region_basic_info_data_64_t bi; mach_msg_type_number_t c2 = VM_REGION_BASIC_INFO_COUNT_64; vm_address_t ra2 = a; vm_size_t rs2 = 0;
    kern_return_t kr2 = vm_region_64(task, &ra2, &rs2, VM_REGION_BASIC_INFO_64, (vm_region_info_t)&bi, &c2, &on);
    printf("rc783: %s region: kr 0x%x starts at the address %s size 0x%llx tag %u share %u; prot %d max %d inherit %u\n", tag, kr, ra == a ? "yes" : "no",
           (unsigned long long)rs, ei.user_tag, ei.share_mode, kr2 ? -1 : bi.protection, kr2 ? -1 : bi.max_protection, kr2 ? 0 : bi.inheritance);
}

static void ring_words(const char *tag, mach_port_t task, uint64_t a)
{
    uint32_t w[32]; vm_size_t got = 0;
    kern_return_t kr = vm_read_overwrite(task, a, sizeof w, (vm_address_t)w, &got);
    char b[400] = ""; int o = 0;
    for (int i = 0; !kr && i < 32; i++) o += snprintf(b + o, sizeof b - o, " %08x", w[i]);
    printf("rc783: %s ring words: kr 0x%x%s\n", tag, kr, b);
}

static void allocate_cases(const char *who, mach_port_t task, int fresh)
{
    char t[64]; uint32_t rw[64]; int rn = 0;
    static const uint32_t cases[][2] = { { 0x3f8, 0x4003f8 }, { 0x3f8, 0x4003f8 }, { 0, 0x4003f8 }, { 0x400, 0x3f8 }, { 1, 1 }, { 0xffffffff, 0xffffffff } };
    for (unsigned k = 0; k < sizeof cases / sizeof *cases; k++) {
        snprintf(t, sizeof t, "%s 4822 (0x%x, 0x%x)%s", who, cases[k][0], cases[k][1], k == 1 ? " again" : "");
        kern_return_t kr = mig(t, task, 4822, cases[k], 2, rw, &rn);
        if (!kr && rn >= 5 && !ring_addr) {
            ring_addr = (uint64_t)rw[3] | (uint64_t)rw[4] << 32;
            printf("rc783: %s: words 3-4 page aligned %s\n", t, ring_addr && !(ring_addr & 0x3fff) ? "yes" : "no");
            region(t, task, ring_addr);
            ring_words(t, task, ring_addr);
        }
        if (!fresh && k == 1) break;
    }
}

int main(int argc, char **argv)
{
    setvbuf(stdout, 0, _IOLBF, 0);
    if (argc > 1 && !strcmp(argv[1], "sleeper")) { sleep(60); return 0; }
    /* reclaim783 direct: 4822 in this process (no fork) as its last act: on an iOS simulator process, whose libmalloc asks for no ring */
    if (argc > 1 && !strcmp(argv[1], "direct")) {
        uint32_t c[2] = { 0x3f8, 0x4003f8 }; uint32_t rw[64]; int rn = 0;
        kern_return_t kr = mig("direct 4822 (0x3f8, 0x4003f8)", mach_task_self(), 4822, c, 2, rw, &rn);
        if (!kr && rn >= 7) { uint64_t a = (uint64_t)rw[3] | (uint64_t)rw[4] << 32; printf("rc783: direct 4822: ring page aligned %s; second word set %s\n", a && !(a & 0x3fff) ? "yes" : "no", rw[5] || rw[6] ? "yes" : "no");
            uint64_t br = 7, dl = 7; mach_error_t me = acct783(mach_task_self(), &br, &dl);
            printf("rc783: direct accounting trap with the ring: kr 0x%x bytes_reclaimed %llu next_deadline %s\n", me, (unsigned long long)br, dl == 7 ? "untouched" : dl ? "set" : "0"); }
        printf("rc783: direct: done\n");
        return 0;
    }
    mach_port_t self = mach_task_self();

    uint64_t br = 7, dl = 7;
    mach_error_t me = acct783(self, &br, &dl);
    printf("rc783: self accounting trap: kr 0x%x bytes_reclaimed %llu next_deadline %s\n", me, (unsigned long long)br, dl == 7 ? "untouched" : dl ? "set" : "0");
    /* a second ring for a task that has one: on the Mac the task is killed (SIGKILL) at once (run 43694676581); in a forked child */
    fflush(stdout);
    pid_t fp = fork();
    if (fp == 0) { uint32_t c[2] = { 0x3f8, 0x4003f8 }; mig("self 4822 (0x3f8, 0x4003f8) with a ring", mach_task_self(), 4822, c, 2, NULL, NULL); printf("rc783: self 4822 with a ring: the task lives on\n"); _exit(0); }
    int st = 0; waitpid(fp, &st, 0);
    printf("rc783: self 4822 with a ring: %s %d\n", WIFSIGNALED(st) ? "killed by signal" : "exit", WIFSIGNALED(st) ? WTERMSIG(st) : WEXITSTATUS(st));

    if (argc > 1 && !strcmp(argv[1], "child")) {
        posix_spawnattr_t at; posix_spawnattr_init(&at); posix_spawnattr_setflags(&at, POSIX_SPAWN_START_SUSPENDED);
        pid_t pid; char *av[] = { argv[0], "sleeper", NULL };
        int e = posix_spawn(&pid, argv[0], NULL, &at, av, environ);
        mach_port_t ct = MACH_PORT_NULL;
        kern_return_t kr = e ? -1 : task_for_pid(self, pid, &ct);
        printf("rc783: child spawn %d task_for_pid kr 0x%x\n", e, kr);
        if (!e && !kr) {
            br = 7; dl = 7; me = acct783(ct, &br, &dl);
            printf("rc783: child accounting trap before a ring: kr 0x%x bytes_reclaimed %llu next_deadline %s\n", me, (unsigned long long)br, dl == 7 ? "untouched" : dl ? "set" : "0");
            allocate_cases("child", ct, 1);
            br = 7; dl = 7; me = acct783(ct, &br, &dl);
            printf("rc783: child accounting trap with a ring: kr 0x%x bytes_reclaimed %llu next_deadline %s\n", me, (unsigned long long)br, dl == 7 ? "untouched" : dl ? "set" : "0");
            /* the private routines next to 4822 (4825, 4827 and 4829 are public): each body size 0-2 words (a wrong size is MIG_BAD_ARGUMENTS),
             * first with 0, then with 0x800 (a capacity or count) */
            static const int ids[] = { 4823, 4824, 4826, 4828, 4830 };
            for (unsigned k = 0; k < sizeof ids / sizeof *ids; k++)
                for (int nw = 0; nw <= 2; nw++)
                    for (uint32_t v = 0; v <= (nw ? 1u : 0u); v++) {
                        uint32_t b[2] = { v ? 0x800 : 0, 0 }; char t[48];
                        snprintf(t, sizeof t, "child %d words %d (0x%x)", ids[k], nw, b[0]); mig(t, ct, ids[k], b, nw, NULL, NULL);
                        if (ring_addr) region(t, ct, ring_addr);
                    }
            if (ring_addr) { region("child after", ct, ring_addr); ring_words("child after", ct, ring_addr); }
        }
        if (!e) { kill(pid, SIGKILL); }
    }
    printf("rc783: done\n");
    return 0;
}
