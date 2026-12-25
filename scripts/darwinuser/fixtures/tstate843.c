/* 10.INIX-843: thread_suspend / thread_get_state / thread_resume on arm64 (MIG thread_act 3605, 3603, 3606). R3 run 40 (14.INIX-809): 12,884
 * thread_get_state calls, all ARM_THREAD_STATE64 with count 68, that dxrun answered "not implemented" (SpringBoard's crash-report thread walk
 * among them). The Mac oracle and the Linux test are the same program:
 *   tstate843          prints "ts843: ..." lines (no addresses: facts only) and "ts843: done"; exit 0
 * Threads: a spinner (spin843 below: known values in x0-x8, x11-x17, x19-x30 and d0-d15, NZCV 0110, a loop that counts), one blocked in a
 * mach_msg receive, one that has exited, a workqueue thread (running a block, then idle in the pool), every thread of the task as a crash
 * reporter walks them; and the calling thread itself. */
#include <dispatch/dispatch.h>
#include <mach/mach.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

extern void spin843(volatile int *stop, volatile uint64_t *counter);
extern char spin843_loop[], spin843_end[];
__asm__(".text\n.p2align 2\n.globl _spin843\n.globl _spin843_loop\n.globl _spin843_end\n"
        "_spin843:\n"
        "  stp x29, x30, [sp, #-16]!\n  stp x19, x20, [sp, #-16]!\n  stp x21, x22, [sp, #-16]!\n  stp x23, x24, [sp, #-16]!\n"
        "  stp x25, x26, [sp, #-16]!\n  stp x27, x28, [sp, #-16]!\n  stp d8, d9, [sp, #-16]!\n  stp d10, d11, [sp, #-16]!\n"
        "  stp d12, d13, [sp, #-16]!\n  stp d14, d15, [sp, #-16]!\n  mov x29, sp\n"
#define XR(n, v) "  movz x" #n ", #0x" v "\n  movk x" #n ", #0x8430, lsl #16\n"
        XR(2, "0202") XR(3, "0303") XR(4, "0404") XR(5, "0505") XR(6, "0606") XR(7, "0707") XR(8, "0808")
        XR(11, "1111") XR(12, "1212") XR(13, "1313") XR(14, "1414") XR(15, "1515") XR(16, "1616") XR(17, "1717")
        XR(19, "1919") XR(20, "2020") XR(21, "2121") XR(22, "2222") XR(23, "2323") XR(24, "2424") XR(25, "2525") XR(26, "2626")
        XR(27, "2727") XR(28, "2828") XR(30, "3030")
#define DR(n, v) "  movz x9, #0x" v "\n  movk x9, #0x8430, lsl #16\n  fmov d" #n ", x9\n"
        DR(0, "0d00") DR(1, "0d01") DR(2, "0d02") DR(3, "0d03") DR(4, "0d04") DR(5, "0d05") DR(6, "0d06") DR(7, "0d07")
        DR(8, "0d08") DR(9, "0d09") DR(10, "0d0a") DR(11, "0d0b") DR(12, "0d0c") DR(13, "0d0d") DR(14, "0d0e") DR(15, "0d0f")
        "  cmp x19, x19\n"
        "_spin843_loop:\n  ldr x9, [x1]\n  add x9, x9, #1\n  str x9, [x1]\n  ldr w10, [x0]\n  cbz w10, _spin843_loop\n"
        "_spin843_end:\n"
        "  ldp d14, d15, [sp], #16\n  ldp d12, d13, [sp], #16\n  ldp d10, d11, [sp], #16\n  ldp d8, d9, [sp], #16\n"
        "  ldp x27, x28, [sp], #16\n  ldp x25, x26, [sp], #16\n  ldp x23, x24, [sp], #16\n  ldp x21, x22, [sp], #16\n"
        "  ldp x19, x20, [sp], #16\n  ldp x29, x30, [sp], #16\n  ret\n");

static volatile int stop;
static volatile uint64_t counter;
static void *spinner(void *a) { (void)a; spin843(&stop, &counter); return 0; }

static mach_port_t rcvport;
static volatile int rcv_done; static volatile kern_return_t rcv_kr; static volatile int rcv_id;
static void *receiver(void *a)
{
    (void)a;
    struct { mach_msg_header_t h; char b[64]; } m;
    rcv_kr = mach_msg(&m.h, MACH_RCV_MSG, 0, sizeof m, rcvport, MACH_MSG_TIMEOUT_NONE, MACH_PORT_NULL);
    rcv_id = rcv_kr ? -1 : m.h.msgh_id; rcv_done = 1;
    return 0;
}
static void *quitter(void *a) { (void)a; return 0; }

static uint64_t X(const uint32_t *w, int i) { return (uint64_t)w[2 * i] | (uint64_t)w[2 * i + 1] << 32; }
static const char *insn(uint64_t pc)
{
    uint32_t i = *(volatile uint32_t *)(pc - 4);
    return i == 0xd4001001 ? "svc #0x80" : (i & 0xffe0001f) == 0xd4200000 ? "brk" : "other";
}

/* ARM_THREAD_STATE64 of the spinner: words 0-57 x0-x28, 58 fp, 60 lr, 62 sp, 64 pc, 66 cpsr, 67 flags */
static void spin_facts(const char *tag, const uint32_t *w, uint64_t lo, uint64_t hi)
{
    static const int rn[] = { 2, 3, 4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 16, 17, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28 };
    int ok = 0; char bad[256] = "";
    for (unsigned k = 0; k < sizeof rn / sizeof *rn; k++) {
        uint64_t want = 0x84300000u | (uint64_t)((rn[k] / 10) << 12 | (rn[k] % 10) << 8 | (rn[k] / 10) << 4 | (rn[k] % 10));
        if (X(w, rn[k]) == want) ok++; else snprintf(bad + strlen(bad), sizeof bad - strlen(bad), " x%d=0x%llx", rn[k], (unsigned long long)X(w, rn[k]));
    }
    uint64_t fp = X(w, 29), lr = X(w, 30), sp = X(w, 31), pc = X(w, 32);
    printf("ts843: %s x2-x8,x11-x17,x19-x28 match %d/24%s; x0 is &stop %s; x1 is &counter %s\n", tag, ok, bad, X(w, 0) == (uint64_t)&stop ? "yes" : "no",
           X(w, 1) == (uint64_t)&counter ? "yes" : "no");
    printf("ts843: %s lr 0x%llx; fp == sp %s; sp in stack %s; pc in loop %s; cpsr 0x%x; flags 0x%x\n", tag, (unsigned long long)lr, fp == sp ? "yes" : "no",
           sp >= lo && sp < hi ? "yes" : "no", pc >= (uint64_t)spin843_loop && pc <= (uint64_t)spin843_end ? "yes" : "no", w[66], w[67]);
}

int main(void)
{
    setvbuf(stdout, 0, _IOLBF, 0);
    printf("ts843: counts THREAD_STATE64 %u UNIFIED %u EXCEPTION_STATE64 %u NEON_STATE64 %u DEBUG_STATE64 %u\n", ARM_THREAD_STATE64_COUNT,
           ARM_UNIFIED_THREAD_STATE_COUNT, ARM_EXCEPTION_STATE64_COUNT, ARM_NEON_STATE64_COUNT, ARM_DEBUG_STATE64_COUNT);
    pthread_t t; pthread_create(&t, 0, spinner, 0);
    while (counter < 1000) usleep(1000);
    thread_act_t th = pthread_mach_thread_np(t);
    uint64_t hi = (uint64_t)pthread_get_stackaddr_np(t), lo = hi - pthread_get_stacksize_np(t);
    uint32_t w[256]; mach_msg_type_number_t n;

    kern_return_t kr = thread_suspend(th);
    uint64_t c0 = counter; usleep(50000); uint64_t c1 = counter;
    printf("ts843: suspend kr 0x%x; counter still while suspended %s\n", kr, c0 == c1 ? "yes" : "no");
    memset(w, 0xee, sizeof w); n = ARM_THREAD_STATE64_COUNT;
    kr = thread_get_state(th, ARM_THREAD_STATE64, w, &n);
    printf("ts843: suspended THREAD_STATE64 count 68: kr 0x%x count %u\n", kr, n);
    if (!kr) spin_facts("suspended", w, lo, hi);
    memset(w, 0xee, sizeof w); n = 200;
    kr = thread_get_state(th, ARM_THREAD_STATE64, w, &n);
    printf("ts843: suspended THREAD_STATE64 count 200: kr 0x%x count %u; word 68 untouched %s\n", kr, n, w[68] == 0xeeeeeeee ? "yes" : "no");
    n = 67; kr = thread_get_state(th, ARM_THREAD_STATE64, w, &n); printf("ts843: THREAD_STATE64 count 67: kr 0x%x count %u\n", kr, n);
    n = 0; kr = thread_get_state(th, ARM_THREAD_STATE64, w, &n); printf("ts843: THREAD_STATE64 count 0: kr 0x%x count %u\n", kr, n);
    n = 68; kr = thread_get_state(th, 99, w, &n); printf("ts843: flavour 99: kr 0x%x count %u\n", kr, n);
    n = 68; kr = thread_get_state(th, 5 /* THREAD_STATE_NONE */, w, &n); printf("ts843: flavour THREAD_STATE_NONE: kr 0x%x count %u\n", kr, n);
    memset(w, 0xee, sizeof w); n = ARM_UNIFIED_THREAD_STATE_COUNT;
    kr = thread_get_state(th, ARM_UNIFIED_THREAD_STATE, w, &n);
    printf("ts843: UNIFIED: kr 0x%x count %u header flavor %u count %u\n", kr, n, w[0], w[1]);
    if (!kr) spin_facts("unified", w + 2, lo, hi);
    memset(w, 0xee, sizeof w); n = ARM_EXCEPTION_STATE64_COUNT;
    kr = thread_get_state(th, ARM_EXCEPTION_STATE64, w, &n);
    printf("ts843: EXCEPTION_STATE64: kr 0x%x count %u far 0x%llx esr 0x%x exception 0x%x\n", kr, n, (unsigned long long)X(w, 0), w[2], w[3]);
    memset(w, 0xee, sizeof w); n = ARM_NEON_STATE64_COUNT;
    kr = thread_get_state(th, ARM_NEON_STATE64, w, &n);
    { int ok = 0, hz = 0; for (int k = 0; k < 16; k++) { if (X(w, 2 * k) == (0x84300d00u | (unsigned)k)) ok++; if (X(w, 2 * k + 1) == 0) hz++; }
      printf("ts843: NEON_STATE64: kr 0x%x count %u q0-q15 low match %d/16 high zero %d/16 fpsr 0x%x fpcr 0x%x\n", kr, n, ok, hz, w[128], w[129]); }
    memset(w, 0xee, sizeof w); n = ARM_DEBUG_STATE64_COUNT;
    kr = thread_get_state(th, ARM_DEBUG_STATE64, w, &n);
    { int z = 1; for (unsigned k = 0; k < n && !kr; k++) z &= w[k] == 0; printf("ts843: DEBUG_STATE64: kr 0x%x count %u all zero %s\n", kr, n, z ? "yes" : "no"); }

    /* suspend counts: twice suspended, resumed once: still stopped; resumed again: runs; a third resume fails */
    kr = thread_suspend(th); printf("ts843: second suspend kr 0x%x\n", kr);
    kr = thread_resume(th); c0 = counter; usleep(50000); c1 = counter;
    printf("ts843: resume 1 of 2 kr 0x%x; still stopped %s\n", kr, c0 == c1 ? "yes" : "no");
    kr = thread_resume(th); c0 = counter; usleep(50000); c1 = counter;
    printf("ts843: resume 2 of 2 kr 0x%x; runs again %s\n", kr, c1 > c0 ? "yes" : "no");
    kr = thread_resume(th); printf("ts843: resume when not suspended: kr 0x%x\n", kr);

    /* a running thread, not suspended: the kernel stops it for the read */
    memset(w, 0xee, sizeof w); n = ARM_THREAD_STATE64_COUNT;
    kr = thread_get_state(th, ARM_THREAD_STATE64, w, &n);
    printf("ts843: running THREAD_STATE64: kr 0x%x count %u\n", kr, n);
    if (!kr) spin_facts("running", w, lo, hi);
    c0 = counter; for (int k = 0; k < 100 && counter == c0; k++) usleep(10000);  /* up to 1 s: a busy Mac VM did not run it within 50 ms */
    printf("ts843: running after the read %s\n", counter > c0 ? "yes" : "no");
    stop = 1; pthread_join(t, 0);

    /* a thread blocked in a mach_msg receive: its state is the trap's; the read must not interrupt the receive */
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &rcvport);
    mach_port_insert_right(mach_task_self(), rcvport, rcvport, MACH_MSG_TYPE_MAKE_SEND);
    pthread_create(&t, 0, receiver, 0); usleep(200000);
    th = pthread_mach_thread_np(t);
    memset(w, 0xee, sizeof w); n = ARM_THREAD_STATE64_COUNT;
    kr = thread_get_state(th, ARM_THREAD_STATE64, w, &n);
    printf("ts843: blocked THREAD_STATE64: kr 0x%x count %u x16 %d insn before pc %s; x0 is the message %s\n", kr, n, (int)X(w, 16), kr ? "-" : insn(X(w, 32)),
           kr ? "-" : X(w, 0) > 0x1000 ? "yes" : "no");
    kr = thread_suspend(th); printf("ts843: blocked suspend kr 0x%x\n", kr);
    n = ARM_THREAD_STATE64_COUNT; kern_return_t kr2 = thread_get_state(th, ARM_THREAD_STATE64, w, &n);
    printf("ts843: blocked suspended THREAD_STATE64: kr 0x%x x16 %d\n", kr2, (int)X(w, 16));
    mach_msg_header_t h = { .msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0), .msgh_size = sizeof h, .msgh_remote_port = rcvport, .msgh_id = 843 };
    mach_msg(&h, MACH_SEND_MSG, sizeof h, 0, MACH_PORT_NULL, MACH_MSG_TIMEOUT_NONE, MACH_PORT_NULL);
    usleep(200000); printf("ts843: blocked and suspended: received while suspended %s\n", rcv_done ? "yes" : "no");
    kr = thread_resume(th); pthread_join(t, 0);
    printf("ts843: blocked resume kr 0x%x; receive kr 0x%x id %d\n", kr, rcv_kr, rcv_id);

    /* a workqueue thread running a block, then idle in the pool (back in workq_kernreturn) */
    {
        static volatile mach_port_t wq_port; static volatile int wq_stop; static volatile uint64_t wq_count;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{ wq_port = mach_thread_self(); while (!wq_stop) wq_count++; });
        while (!wq_port || wq_count < 1000) usleep(1000);
        kr = thread_suspend(wq_port); c0 = wq_count; usleep(50000); c1 = wq_count;
        n = ARM_THREAD_STATE64_COUNT; kr2 = thread_get_state(wq_port, ARM_THREAD_STATE64, w, &n);
        printf("ts843: workqueue running: suspend kr 0x%x stopped %s; THREAD_STATE64 kr 0x%x count %u\n", kr, c0 == c1 ? "yes" : "no", kr2, n);
        kr = thread_resume(wq_port); c0 = wq_count; usleep(50000);
        printf("ts843: workqueue resume kr 0x%x runs again %s\n", kr, wq_count > c0 ? "yes" : "no");
        wq_stop = 1; usleep(500000);
        n = ARM_THREAD_STATE64_COUNT; kr = thread_get_state(wq_port, ARM_THREAD_STATE64, w, &n);
        printf("ts843: workqueue idle: THREAD_STATE64 kr 0x%x count %u x16 %d\n", kr, n, kr ? 0 : (int)X(w, 16));
    }

    /* every other thread of the task, as a crash reporter walks them: suspend, read, resume */
    {
        thread_act_array_t ths; mach_msg_type_number_t nth = 0;
        kr = task_threads(mach_task_self(), &ths, &nth);
        mach_port_t me = mach_thread_self(); int bad = 0, others = 0;
        for (unsigned k = 0; k < nth; k++) {
            if (ths[k] == me) continue;
            others++;
            kern_return_t a = thread_suspend(ths[k]);
            n = ARM_THREAD_STATE64_COUNT; kern_return_t b = thread_get_state(ths[k], ARM_THREAD_STATE64, w, &n);
            kern_return_t c = thread_resume(ths[k]);
            if (a || b || c || n != 68) { bad++; printf("ts843: walk thread %u: suspend 0x%x get 0x%x count %u resume 0x%x\n", k, a, b, n, c); }
        }
        printf("ts843: walk task_threads kr 0x%x: other threads %s, all suspend/get/resume 0 %s\n", kr, others > 0 ? "yes" : "no", bad ? "no" : "yes");
    }

    /* the calling thread */
    memset(w, 0xee, sizeof w); n = ARM_THREAD_STATE64_COUNT;
    kr = thread_get_state(mach_thread_self(), ARM_THREAD_STATE64, w, &n);
    printf("ts843: self THREAD_STATE64: kr 0x%x count %u x16 %d insn before pc %s\n", kr, n, (int)X(w, 16), kr ? "-" : insn(X(w, 32)));

    /* a thread that has exited (its port kept) */
    pthread_create(&t, 0, quitter, 0);
    th = pthread_mach_thread_np(t);
    mach_port_mod_refs(mach_task_self(), th, MACH_PORT_RIGHT_SEND, 1);
    pthread_join(t, 0); usleep(100000);
    n = ARM_THREAD_STATE64_COUNT; kr = thread_get_state(th, ARM_THREAD_STATE64, w, &n);
    printf("ts843: exited THREAD_STATE64: kr 0x%x\n", kr);
    kr = thread_suspend(th); printf("ts843: exited suspend: kr 0x%x\n", kr);
    printf("ts843: done\n");
    return 0;
}
