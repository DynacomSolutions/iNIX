/* 14.INIX-830 (for R3, 14.INIX-809): the main queue's wake-up under a CFRunLoop main thread. R3 run 30: a SpringBoard workqueue
 * thread waits in dispatch_sync onto the main queue (__dispatch_thread_main_event_wait_slow) while the main thread goes on in
 * CFRunLoopServiceMachPort and never drains the main queue.
 *   mainq830 [ROUNDS]   prints "mainq830 ok ROUNDS ..." and exits 0; a stall of 10 s prints "mainq830 FAIL stall" and exits 1
 * The main thread runs CFRunLoopRun with a 1 ms repeating timer and, from the timer, short nested runs in the default mode and in a
 * private mode (as UIKit and FrontBoard do); NW workers do dispatch_sync and dispatch_async onto the main queue, and one more thread
 * calls CFRunLoopWakeUp on the main run loop in a loop. A watchdog checks that the main queue makes progress. */
#include <CoreFoundation/CoreFoundation.h>
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#define NW 4
static int rounds = 2000;
static atomic_long syncs, asyncs, ticks, nested, wakes;
static atomic_int workers_done, stop;
static CFRunLoopRef mainrl;

static void *worker(void *arg)
{
    long id = (long)arg;
    for (int i = 0; i < rounds && !atomic_load(&stop); i++) {
        dispatch_sync(dispatch_get_main_queue(), ^{ atomic_fetch_add(&syncs, 1); });
        if ((i + id) % 3 == 0) dispatch_async(dispatch_get_main_queue(), ^{ atomic_fetch_add(&asyncs, 1); });
        if (i % 50 == 0) usleep(200);
    }
    if (atomic_fetch_add(&workers_done, 1) + 1 == NW)
        dispatch_async(dispatch_get_main_queue(), ^{ CFRunLoopStop(CFRunLoopGetMain()); });
    return 0;
}

static void *waker(void *arg)
{
    (void)arg;
    while (!atomic_load(&stop)) { CFRunLoopWakeUp(mainrl); atomic_fetch_add(&wakes, 1); usleep(100); }
    return 0;
}

static void *watchdog(void *arg)
{
    (void)arg;
    long last = -1; int still = 0;
    while (!atomic_load(&stop)) {
        sleep(1);
        long now = atomic_load(&syncs) + atomic_load(&asyncs);
        if (now == last && atomic_load(&workers_done) < NW) {
            if (++still >= 10) {
                printf("mainq830 FAIL stall: syncs %ld asyncs %ld ticks %ld nested %ld wakes %ld workers done %d\n", atomic_load(&syncs),
                       atomic_load(&asyncs), atomic_load(&ticks), atomic_load(&nested), atomic_load(&wakes), atomic_load(&workers_done));
                fflush(stdout);
                _exit(1);
            }
        } else still = 0;
        last = now;
    }
    return 0;
}

static void tick(CFRunLoopTimerRef t, void *info)
{
    (void)t; (void)info;
    long n = atomic_fetch_add(&ticks, 1);
    if (n % 7 == 0) { atomic_fetch_add(&nested, 1); CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.002, true); }
    if (n % 11 == 0) { atomic_fetch_add(&nested, 1); CFRunLoopRunInMode(CFSTR("mainq830.private"), 0.002, true); }
}

int main(int argc, char **argv)
{
    if (argc > 1) rounds = atoi(argv[1]);
    setvbuf(stdout, 0, _IOLBF, 0);
    mainrl = CFRunLoopGetMain();
    CFRunLoopTimerRef t = CFRunLoopTimerCreate(0, CFAbsoluteTimeGetCurrent() + 0.001, 0.001, 0, 0, tick, 0);
    CFRunLoopAddTimer(mainrl, t, kCFRunLoopCommonModes);
    pthread_t th;
    pthread_create(&th, 0, watchdog, 0); pthread_detach(th);
    pthread_create(&th, 0, waker, 0); pthread_detach(th);
    for (long i = 0; i < NW; i++) { pthread_create(&th, 0, worker, (void *)i); pthread_detach(th); }
    CFRunLoopRun();
    atomic_store(&stop, 1);
    printf("mainq830 ok %d syncs %ld asyncs %ld ticks %ld nested %ld\n", rounds, atomic_load(&syncs), atomic_load(&asyncs), atomic_load(&ticks),
           atomic_load(&nested));
    return atomic_load(&syncs) == (long)rounds * NW ? 0 : 1;
}
