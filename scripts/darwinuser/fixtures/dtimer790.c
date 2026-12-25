/* 10.INIX-790: dispatch timer sources on workloops under dxrun. A workloop with a scheduler priority (backboardd's, and those in an app
 * with async XCTest cases) is a kernel workloop that libdispatch makes with kqueue_workloop_ctl(KQ_WORKLOOP_CREATE). Without that call
 * libdispatch serves the workloop from a pthread root queue (its simulator fallback), and the first timer source event on a queue of
 * that workloop crashed in __dispatch_source_invoke (fault 0x2c: DISPATCH_WLH_ANON + 0x30, the workloop's timer heap).
 * Each round: one-shot and repeating timer sources on serial queues, on plain workloops, on a workloop with a scheduler priority and
 * a queue that targets it, and on the global queues; dispatch_after; cancellation of armed timers; a semaphore wait with a timeout.
 * Prints "dtimer790 ok ROUNDS" and exits 0.
 *   dtimer790 [ROUNDS]   default 40 */
#include <dispatch/dispatch.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

/* libdispatch SPI (workloop_private.h in apple-oss-distributions/libdispatch), exported by libdispatch.dylib */
extern void dispatch_workloop_set_scheduler_priority(dispatch_workloop_t workloop, int priority, uint64_t flags);

static atomic_int fired, after;

static dispatch_source_t timer(dispatch_queue_t q, uint64_t ns, uint64_t interval, int cancel_after)
{
    dispatch_source_t s = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, q);
    __block int n = 0;
    dispatch_source_set_event_handler(s, ^{
        atomic_fetch_add(&fired, 1);
        if (++n >= cancel_after) dispatch_source_cancel(s);
    });
    dispatch_source_set_cancel_handler(s, ^{ dispatch_release(s); });
    dispatch_source_set_timer(s, dispatch_time(DISPATCH_TIME_NOW, (int64_t)ns), interval, 0);
    dispatch_activate(s);
    return s;
}

int main(int argc, char **argv)
{
    int rounds = argc > 1 ? atoi(argv[1]) : 40;
    dispatch_queue_t serial = dispatch_queue_create("dtimer790.serial", NULL);
    dispatch_workloop_t wl = dispatch_workloop_create("dtimer790.workloop");
    dispatch_queue_t onwl = dispatch_queue_create_with_target("dtimer790.onwl", DISPATCH_QUEUE_SERIAL, wl);
    dispatch_queue_t glob = dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0);
    dispatch_workloop_t pwl = dispatch_workloop_create_inactive("dtimer790.prio");
    dispatch_workloop_set_scheduler_priority(pwl, 47, 0);
    dispatch_activate(pwl);
    dispatch_queue_t onpwl = dispatch_queue_create_with_target("dtimer790.onprio", DISPATCH_QUEUE_SERIAL, pwl);
    enum { NQ = 6 };
    for (int r = 0; r < rounds; r++) {
        dispatch_group_t g = dispatch_group_create();
        dispatch_queue_t qs[NQ] = { serial, onwl, (dispatch_queue_t)wl, glob, onpwl, (dispatch_queue_t)pwl };
        for (int i = 0; i < NQ; i++) {
            timer(qs[i], 1000000ull * (1 + i), DISPATCH_TIME_FOREVER, 1);                 /* one shot */
            timer(qs[i], 500000ull, 1000000ull, 3);                                       /* repeating, cancelled from its handler */
            dispatch_source_t armed = timer(qs[i], 60ull * 1000000000ull, DISPATCH_TIME_FOREVER, 1); /* armed far out */
            dispatch_retain(armed);
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2000000), qs[i], ^{ dispatch_source_cancel(armed); dispatch_release(armed); });
            dispatch_group_enter(g);
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 1000000ull * (i + 1)), qs[i], ^{ atomic_fetch_add(&after, 1); dispatch_group_leave(g); });
        }
        dispatch_semaphore_t sem = dispatch_semaphore_create(0);
        if (!dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 3000000))) { puts("dtimer790 semaphore did not time out"); return 1; }
        dispatch_release(sem);
        if (dispatch_group_wait(g, dispatch_time(DISPATCH_TIME_NOW, 30ull * 1000000000ull))) { printf("dtimer790 round %d: dispatch_after did not fire\n", r); return 1; }
        dispatch_release(g);
    }
    /* let the last round's timers fire and cancel */
    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 200000000));
    if (atomic_load(&after) != rounds * NQ) { printf("dtimer790 dispatch_after %d of %d\n", atomic_load(&after), rounds * NQ); return 1; }
    printf("dtimer790 ok %d (timer events %d)\n", rounds, atomic_load(&fired));
    return 0;
}
