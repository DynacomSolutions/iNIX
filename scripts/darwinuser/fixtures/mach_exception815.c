/* 15.815: Run the Mach exception RPCs and hardware faults without dyld or an SDK. */
typedef unsigned int u32;
typedef unsigned long u64;

enum {
    COMPLEX = 0x80000000u, COPY_SEND = 19, MAKE_SEND = 20, MAKE_SEND_ONCE = 21,
    MOVE_SEND = 17, MOVE_SEND_ONCE = 18,
    BAD_ACCESS = 1 << 1, BAD_INSTRUCTION = 1 << 2, WIDE_CODES = 0x80000000u,
    DEFAULT = 1, STATE = 2, STATE_IDENTITY = 3, ARM64_STATE = 6, STATE_WORDS = 68,
    PAGE = 16384, DEAD_NAME = 4, TYPE_DEAD_NAME = 0x100000,
    INVALID_NAME = 15, SEND_INVALID_DEST = 0x10000003,
};

static inline u64 call(int n, u64 a, u64 b, u64 c, u64 d, u64 e, u64 f)
{
    register u64 x0 __asm__("x0") = a;
    register u64 x1 __asm__("x1") = b;
    register u64 x2 __asm__("x2") = c;
    register u64 x3 __asm__("x3") = d;
    register u64 x4 __asm__("x4") = e;
    register u64 x5 __asm__("x5") = f;
    register long x16 __asm__("x16") = n;
    __asm__ volatile("svc #0x80" : "+r"(x0), "+r"(x1) :
                     "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x16) : "cc", "memory");
    return x0;
}

static __attribute__((noreturn)) void finish(int status)
{
    call(1, status, 0, 0, 0, 0, 0);
    __builtin_unreachable();
}

#define CHECK(test) do { if (!(test)) finish(1 + (__LINE__ - 1) % 255); } while (0)

static u32 msg(u32 *m, u32 option, u32 send_words, u32 recv_words, u32 port)
{
    if (send_words) m[1] = send_words * 4;
    return (u32)call(-31, (u64)m, option, send_words * 4, recv_words * 4, port, 0);
}

static u32 right(u32 task)
{
    u32 port;
    CHECK(!call(-16, task, 1, (u64)&port, 0, 0, 0)); /* receive */
    return port;
}

static void deallocate(u32 task, u32 name)
{
    CHECK(!call(-18, task, name, 0, 0, 0, 0));
}

struct action { u32 mask, port, behavior, flavor; };

static void rpc(u32 task, u32 target, u32 id, struct action new, u32 disp,
                const struct action *expected, u32 count)
{
    int get = id == 3414 || id == 3614, set = id == 3413 || id == 3613;
    u32 reply = (u32)call(-26, 0, 0, 0, 0, 0, 0);
    u32 m[160];
    m[0] = COPY_SEND | MAKE_SEND_ONCE << 8;
    m[2] = target; m[3] = reply; m[4] = 0; m[5] = id;
    u32 n = 6;
    if (!get) {
        m[0] |= COMPLEX;
        m[n++] = 1; m[n++] = new.port; m[n++] = 0; m[n++] = disp << 16;
    }
    m[n++] = 0; m[n++] = 1;
    m[n++] = new.mask;
    if (!get) { m[n++] = new.behavior; m[n++] = new.flavor; }
    CHECK(!msg(m, 3, n, 160, reply));
    CHECK(m[5] == id + 100);
    if (set) {
        CHECK(m[1] == 36 && m[8] == 0);
    } else {
        CHECK((m[0] & COMPLEX) && m[6] == 32 && m[105] == count);
        CHECK(m[1] == (106 + 3 * count) * 4);
        for (u32 i = 0; i < count; i++) {
            u32 name = m[7 + 3 * i];
            CHECK(name == expected[i].port && m[106 + i] == expected[i].mask);
            CHECK(m[106 + count + i] == expected[i].behavior && m[106 + 2 * count + i] == expected[i].flavor);
            if (name) deallocate(task, name);
        }
    }
    CHECK(!call(-19, task, reply, 1, -1, 0, 0));
}

static void round_trip(u32 task, u32 target, u32 set, u32 first, u32 second)
{
    const struct action original = { BAD_ACCESS | BAD_INSTRUCTION, first, DEFAULT, 0 };
    const struct action replacement = { BAD_ACCESS, second, STATE_IDENTITY | WIDE_CODES, ARM64_STATE };
    const struct action old = { BAD_ACCESS, first, DEFAULT, 0 };
    const struct action split[] = { replacement, { BAD_INSTRUCTION, first, DEFAULT, 0 } };
    const struct action cleared = { BAD_ACCESS | BAD_INSTRUCTION, 0, 0, 0 };
    rpc(task, target, set, original, MAKE_SEND, 0, 0);
    deallocate(task, first); /* The earlier guest send right is independent of the registrations. */
    rpc(task, target, set + 1, original, 0, &original, 1);
    CHECK(!call(-21, task, second, second, MAKE_SEND, 0, 0));
    rpc(task, target, set + 2, replacement, MOVE_SEND, &old, 1);
    rpc(task, target, set + 1, original, 0, split, 2);
    rpc(task, target, set, cleared, COPY_SEND, 0, 0);
    rpc(task, target, set + 1, cleared, 0, &cleared, 1);
}

static void check_dead_allocation(u32 task)
{
    u32 name, type;
    CHECK(!call(-16, task, DEAD_NAME, (u64)&name, 0, 0, 0)); /* mach_port_allocate */
    CHECK(!call(-76, task, name, (u64)&type, 0, 0, 0) && type == TYPE_DEAD_NAME);

    u32 reply = (u32)call(-26, 0, 0, 0, 0, 0, 0);
    u32 m[32] = { COPY_SEND | MAKE_SEND_ONCE << 8, 0, task, reply, 0, 3207,
                  0, 1, name, DEAD_NAME }; /* mach_port_get_refs */
    CHECK(!msg(m, 3, 10, 32, reply));
    CHECK(m[1] == 40 && m[5] == 3307 && !m[8] && m[9] == 1);
    CHECK(!call(-19, task, reply, 1, -1, 0, 0));

    deallocate(task, name);
    CHECK(call(-76, task, name, (u64)&type, 0, 0, 0) == INVALID_NAME);
}

static void check_dead_registration(u32 task)
{
    u32 port = right(task), type;
    struct action action = { BAD_ACCESS, port, DEFAULT, 0 };
    struct action clear = { BAD_ACCESS, 0, 0, 0 };
    CHECK(!call(-21, task, port, port, MAKE_SEND, 0, 0));
    rpc(task, task, 3413, action, COPY_SEND, 0, 0);
    CHECK(!call(-19, task, port, 1, -1, 0, 0));
    CHECK(!call(-76, task, port, (u64)&type, 0, 0, 0) && type == TYPE_DEAD_NAME);
    CHECK(!call(-19, task, port, DEAD_NAME, -1, 0, 0));
    CHECK(call(-76, task, port, (u64)&type, 0, 0, 0) == INVALID_NAME);
    u32 other = right(task);
    CHECK((other >> 8) != (port >> 8));
    rpc(task, task, 3413, clear, COPY_SEND, 0, 0);
    u32 reused = right(task);
    CHECK((reused >> 8) == (port >> 8));
    CHECK(!call(-19, task, reused, 1, -1, 0, 0));
    CHECK(!call(-19, task, other, 1, -1, 0, 0));
}

/* The receive rights stay in the task. The listener checks which port received
 * each message and the worker verifies that success changed its execution. */
struct run { u32 task, task_port, thread_port, worker; u64 guard; int failed_reply; };

static void signal_trampoline(u64 catcher, u64 style, int signum, const void *si)
{
    (void)style; (void)si;
    CHECK(signum == 11);
    CHECK(__atomic_load_n(&((struct run *)catcher)->failed_reply, __ATOMIC_ACQUIRE));
    finish(0);
}

static u64 load(u64 addr)
{
    register u64 value __asm__("x0");
    __asm__ volatile("ldr %0, [%1]" : "=r"(value) : "r"(addr) : "memory");
    return value;
}

static void worker(struct run *run, u32 self)
{
    __atomic_store_n(&run->worker, self, __ATOMIC_RELEASE);
    for (u32 i = 0; i < 6; i++) {
        u32 behavior = DEFAULT + i % 3, wide = i < 3 ? 0 : WIDE_CODES;
        struct action task = { BAD_ACCESS, run->task_port, behavior | wide, ARM64_STATE };
        struct action thread = { BAD_ACCESS, i % 2 ? run->thread_port : 0, behavior | wide, ARM64_STATE };
        rpc(run->task, run->task, 3413, task, MAKE_SEND, 0, 0);
        if (i == 0) thread.port = right(run->task);
        rpc(run->task, self, 3613, thread, MAKE_SEND, 0, 0);
        if (i == 0) CHECK(!call(-19, run->task, thread.port, 1, -1, 0, 0));
        if (behavior == DEFAULT) {
            CHECK(!call(74, run->guard, PAGE, 0, 0, 0, 0));
            CHECK(load(run->guard) == 42); /* The listener makes the page accessible. */
        } else {
            CHECK(load(0) == 43); /* Resume past a genuine null dereference with a new x0. */
        }
    }

    struct action task = { BAD_ACCESS, run->task_port, STATE | WIDE_CODES, ARM64_STATE };
    struct action thread = { BAD_ACCESS, run->thread_port, STATE | WIDE_CODES, ARM64_STATE };
    rpc(run->task, run->task, 3413, task, MAKE_SEND, 0, 0);
    rpc(run->task, self, 3613, thread, MAKE_SEND, 0, 0);
    CHECK(load(0) == 43); /* The task handler recovers after the thread handler times out. */
    struct action clear = { BAD_ACCESS, 0, 0, 0 };
    rpc(run->task, self, 3613, clear, COPY_SEND, 0, 0);
    CHECK(load(0) == 43); /* A new fault uses the same exception message ID. */

    task.behavior = DEFAULT | WIDE_CODES;
    task.flavor = 0;
    rpc(run->task, run->task, 3413, task, MAKE_SEND, 0, 0);
    u64 sigaction[] = { (u64)run, (u64)signal_trampoline, 0x40ul << 32 };
    CHECK(!call(46, 11, (u64)sigaction, 0, 0, 0, 0));
    load(0);
    finish(__LINE__);
}

static void read_fault_state(u32 task, u32 worker, u64 *pc, u64 *x0)
{
    u32 reply = (u32)call(-26, 0, 0, 0, 0, 0, 0);
    u32 m[80] = { COPY_SEND | MAKE_SEND_ONCE << 8, 0, worker, reply, 0, 3603, 0, 1,
                  ARM64_STATE, STATE_WORDS };
    CHECK(!msg(m, 3, 10, 80, reply));
    CHECK(m[5] == 3703 && m[8] == 0 && m[9] == STATE_WORDS);
    *pc = (u64)m[10 + 65] << 32 | m[10 + 64];
    *x0 = (u64)m[11] << 32 | m[10];
    CHECK(!call(-19, task, reply, 1, -1, 0, 0));
}

static void thread_control(u32 task, u32 worker, u32 id)
{
    u32 reply = (u32)call(-26, 0, 0, 0, 0, 0, 0);
    u32 m[12] = { COPY_SEND | MAKE_SEND_ONCE << 8, 0, worker, reply, 0, id };
    CHECK(!msg(m, 3, 6, 12, reply));
    CHECK(m[5] == id + 100 && m[8] == 0);
    CHECK(!call(-19, task, reply, 1, -1, 0, 0));
}

static void state_reply(u32 *reply, const u32 *request, u32 offset, u32 value)
{
    CHECK(request[offset] == ARM64_STATE && request[offset + 1] == STATE_WORDS);
    reply[0] = MOVE_SEND_ONCE; reply[2] = request[2]; reply[3] = 0;
    reply[4] = 0; reply[5] = request[5] + 100; reply[6] = 0; reply[7] = 1; reply[8] = 0;
    for (u32 j = 0; j < 2 + STATE_WORDS; j++) reply[9 + j] = request[offset + j];
    reply[11] = value; reply[12] = 0;
    reply[11 + 64] += 4;
    if (reply[11 + 64] < 4) reply[11 + 65]++;
}

static void check_timeout(struct run *run)
{
    u32 late[100], current[100], reply[11 + STATE_WORDS], type;
    const u32 state_offset = 14; /* Wide codes, no identity descriptors. */
    CHECK(!msg(late, 2, 0, 100, run->thread_port));
    CHECK(late[5] == 2406);
    CHECK(!msg(current, 2, 0, 100, run->task_port)); /* Fallback after timeout. */
    CHECK(current[5] == late[5]);
    state_reply(reply, current, state_offset, 43);
    CHECK(!msg(reply, 1, 11 + STATE_WORDS, 0, 0));

    CHECK(!msg(current, 2, 0, 100, run->task_port)); /* Next fault. */
    CHECK(current[5] == late[5]);
    CHECK(!call(-76, run->task, late[2], (u64)&type, 0, 0, 0) && type == TYPE_DEAD_NAME);
    CHECK((late[2] >> 8) != (current[2] >> 8));
    state_reply(reply, late, state_offset, 99);
    CHECK(msg(reply, 1, 11 + STATE_WORDS, 0, 0) == SEND_INVALID_DEST);
    deallocate(run->task, late[2]);
    CHECK(call(-76, run->task, late[2], (u64)&type, 0, 0, 0) == INVALID_NAME);

    state_reply(reply, current, state_offset, 43);
    CHECK(!msg(reply, 1, 11 + STATE_WORDS, 0, 0));
}

static void listener(struct run *run, u32 self)
{
    (void)self;
    for (u32 i = 0; i <= 6; i++) {
        int failure = i == 6, wide = i >= 3;
        if (failure) check_timeout(run);
        u32 behavior = DEFAULT + i % 3;
        u32 port = i % 2 ? run->thread_port : run->task_port;
        u32 m[100], r[11 + STATE_WORDS];
        CHECK(!msg(m, 2, 0, 100, port));
        CHECK(m[5] == (wide ? 2404 : 2400) + behavior && m[3] == port && m[2]);
        u32 n = 6;
        u32 worker = __atomic_load_n(&run->worker, __ATOMIC_ACQUIRE);
        if (behavior != STATE) {
            CHECK((m[0] & COMPLEX) && m[6] == 2 && m[7] == worker && m[10] == run->task);
            if (i == 0) {
                u64 pc, x0;
                read_fault_state(run->task, worker, &pc, &x0);
                CHECK(pc != 0);
            }
            deallocate(run->task, m[7]);
            deallocate(run->task, m[10]);
            n = 13;
        } else {
            CHECK(!(m[0] & COMPLEX));
        }
        CHECK(m[n + 2] == 1 && m[n + 3] == 2); /* EXC_BAD_ACCESS, two codes */
        n += 4;
        CHECK(m[n] == (behavior == DEFAULT && !failure ? 2u : 1u));
        u64 addr = wide ? ((u64)m[n + 3] << 32) | m[n + 2] : m[n + 1];
        n += wide ? 4 : 2;
        r[0] = MOVE_SEND_ONCE; r[2] = m[2]; r[3] = 0; r[4] = 0; r[5] = m[5] + 100;
        r[6] = 0; r[7] = 1; r[8] = failure ? 5 : 0;
        u32 words = 9;
        if (failure) {
            CHECK(!addr);
            __atomic_store_n(&run->failed_reply, 1, __ATOMIC_RELEASE);
        } else if (behavior == DEFAULT) {
            CHECK(addr == (wide ? run->guard : (u32)run->guard));
            CHECK(!call(74, run->guard, PAGE, 3, 0, 0, 0));
            *(volatile u64 *)run->guard = 42;
        } else {
            CHECK(!addr);
            words = 11 + STATE_WORDS;
            state_reply(r, m, n, 43);
        }
        if (i == 1) thread_control(run->task, worker, 3605); /* thread_suspend */
        CHECK(!msg(r, 1, words, 0, 0));
        if (i == 1) {
            u64 pc, x0, expected_pc = (u64)r[11 + 65] << 32 | r[11 + 64];
            /* Give the faulting thread time to accept the reply while suspended. */
            for (int attempt = 0; attempt < 100; attempt++) {
                read_fault_state(run->task, worker, &pc, &x0);
                if (pc == expected_pc && x0 == 43) break;
                call(-61, 0, 2, 10, 0, 0, 0);
            }
            CHECK(pc == expected_pc && x0 == 43);
            thread_control(run->task, worker, 3606); /* thread_resume */
        }
    }
}

typedef void (*entry)(struct run *, u32);
static void thread_start(u64 pthread, u32 self, entry fn, struct run *run)
{
    (void)pthread;
    fn(run, self);
    call(361, 0, 0, self, 0, 0, 0);
    __builtin_unreachable();
}

static void start_thread(entry fn, struct run *run)
{
    u64 stack = call(197, 0, 4 * PAGE, 3, 0x1002, -1, 0);
    CHECK(stack >= PAGE);
    CHECK(call(360, (u64)fn, (u64)run, stack + 4 * PAGE, stack, 0x01000000, 0) == stack);
}

__attribute__((section(".text.entry"), noreturn)) void fixture(void)
{
    u32 task = (u32)call(-28, 0, 0, 0, 0, 0, 0);
    u32 self = (u32)call(-27, 0, 0, 0, 0, 0, 0);
    u32 first = right(task), second = right(task);
    CHECK(!call(-21, task, first, first, MAKE_SEND, 0, 0));
    round_trip(task, task, 3413, first, second);
    CHECK(!call(-21, task, first, first, MAKE_SEND, 0, 0));
    round_trip(task, self, 3613, first, second);
    check_dead_registration(task);
    check_dead_allocation(task);

    struct run run = { task, first, second, 0, 0, 0 };
    run.guard = call(197, 0, PAGE, 0, 0x1002, -1, 0);
    CHECK(run.guard >= PAGE);
    call(366, (u64)thread_start, 0, 0, 0, 0, 0);
    start_thread(listener, &run);
    start_thread(worker, &run);
    for (;;) call(-61, 0, 1, 1, 0, 0, 0);
}
