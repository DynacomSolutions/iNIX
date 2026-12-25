/* 10.INIX-671: a contended pthread read-write lock under dxrun. libpthread keeps the lock's state in three sequence words in
 * user memory and enters the kernel only when it must block (psynch_rw_rdlock 306, psynch_rw_wrlock 307) or hand the lock
 * on (psynch_rw_unlock 308). The kernel's reply (the "update bits") tells the woken threads what they were granted.
 *   rwlock671 [ROUNDS]   prints "rwlock671: ok"
 * Phases:
 *   1 readers block behind a writer, all are let in together when it unlocks;
 *   2 a writer blocks behind readers and gets the lock when the last reader leaves;
 *   3 writers queue behind a writer and get the lock one at a time;
 *   4 mixed stress: readers and writers on two locks, with exclusion checked on every grant. */
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <errno.h>

#define NR 4
#define NW 2

static pthread_rwlock_t lk = PTHREAD_RWLOCK_INITIALIZER;
static atomic_int readers, writers, inside, fails, phase_hits;
static int rounds = 300;

static void fail(const char *m) { atomic_fetch_add(&fails, 1); printf("rwlock671: FAIL %s\n", m); fflush(stdout); }

static void enter_read(pthread_rwlock_t *l, atomic_int *r, atomic_int *w)
{
    if (pthread_rwlock_rdlock(l)) fail("rdlock error");
    atomic_fetch_add(r, 1);
    if (atomic_load(w)) fail("reader inside with a writer");
}
static void leave_read(pthread_rwlock_t *l, atomic_int *r)
{
    atomic_fetch_sub(r, 1);
    if (pthread_rwlock_unlock(l)) fail("unlock (read) error");
}
static void enter_write(pthread_rwlock_t *l, atomic_int *r, atomic_int *w)
{
    if (pthread_rwlock_wrlock(l)) fail("wrlock error");
    if (atomic_fetch_add(w, 1) != 0) fail("two writers inside");
    if (atomic_load(r)) fail("writer inside with readers");
}
static void leave_write(pthread_rwlock_t *l, atomic_int *w)
{
    atomic_fetch_sub(w, 1);
    if (pthread_rwlock_unlock(l)) fail("unlock (write) error");
}

/* phase 1: readers wait for main's write lock; they then hold it at once, together */
static void *p1_reader(void *x)
{
    (void)x;
    enter_read(&lk, &readers, &writers);
    atomic_fetch_add(&inside, 1);
    for (int i = 0; i < 2000 && atomic_load(&inside) < NR; i++) usleep(1000);
    if (atomic_load(&inside) < NR) fail("readers not admitted together");
    leave_read(&lk, &readers);
    return 0;
}

/* phase 2/3: a writer that waits */
static void *p_writer(void *x)
{
    (void)x;
    enter_write(&lk, &readers, &writers);
    atomic_fetch_add(&phase_hits, 1);
    usleep(2000);
    leave_write(&lk, &writers);
    return 0;
}

/* phase 4 */
static pthread_rwlock_t lk2;
static atomic_int r2, w2;
static long shared_val, shared_copy;
static void *s_reader(void *x)
{
    long id = (long)x;
    for (int i = 0; i < rounds; i++) {
        pthread_rwlock_t *l = (i + id) & 1 ? &lk : &lk2;
        atomic_int *r = l == &lk ? &readers : &r2, *w = l == &lk ? &writers : &w2;
        enter_read(l, r, w);
        if (l == &lk && shared_val != shared_copy) fail("torn read");
        if ((i & 7) == 0) sched_yield();
        if ((i & 15) == 5) usleep(100); /* hold it a while so writers queue in the kernel */
        leave_read(l, r);
    }
    return 0;
}
static void *s_writer(void *x)
{
    long id = (long)x;
    for (int i = 0; i < rounds / 2; i++) {
        pthread_rwlock_t *l = (i + id) & 1 ? &lk : &lk2;
        atomic_int *r = l == &lk ? &readers : &r2, *w = l == &lk ? &writers : &w2;
        if ((i & 15) == 3) {
            int e = pthread_rwlock_trywrlock(l);
            if (e == EBUSY) continue;
            if (e) { fail("trywrlock error"); continue; }
            if (atomic_fetch_add(w, 1) != 0) fail("two writers inside (try)");
            if (atomic_load(r)) fail("try writer inside with readers");
        } else enter_write(l, r, w);
        if (l == &lk) { shared_val++; sched_yield(); shared_copy = shared_val; }
        if ((i & 3) == 0) usleep(200); /* and readers queue behind the writer */
        leave_write(l, w);
    }
    return 0;
}

static void spawn(pthread_t *t, int n, void *(*f)(void *))
{
    for (long i = 0; i < n; i++) if (pthread_create(&t[i], 0, f, (void *)i)) { printf("rwlock671: pthread_create\n"); exit(1); }
}
static void join(pthread_t *t, int n) { for (int i = 0; i < n; i++) pthread_join(t[i], 0); }

int main(int argc, char **argv)
{
    if (argc > 1) rounds = atoi(argv[1]);
    pthread_t tr[NR], tw[NW + 1];
    setvbuf(stdout, 0, _IONBF, 0);

    /* phase 1 */
    enter_write(&lk, &readers, &writers);
    spawn(tr, NR, p1_reader);
    usleep(200000); /* let the readers reach the kernel */
    if (atomic_load(&readers)) fail("reader got in past a writer");
    leave_write(&lk, &writers);
    join(tr, NR);
    printf("rwlock671: phase 1 readers-behind-writer %s\n", atomic_load(&fails) ? "FAIL" : "ok");

    /* phase 2 */
    enter_read(&lk, &readers, &writers);
    atomic_store(&phase_hits, 0);
    spawn(tw, 1, p_writer);
    usleep(200000);
    if (atomic_load(&phase_hits)) fail("writer got in past a reader");
    if (pthread_rwlock_tryrdlock(&lk) != EBUSY) fail("tryrdlock with a writer waiting did not fail");
    leave_read(&lk, &readers);
    join(tw, 1);
    if (atomic_load(&phase_hits) != 1) fail("waiting writer never got the lock");
    printf("rwlock671: phase 2 writer-behind-reader %s\n", atomic_load(&fails) ? "FAIL" : "ok");

    /* phase 3 */
    enter_write(&lk, &readers, &writers);
    atomic_store(&phase_hits, 0);
    spawn(tw, NW + 1, p_writer);
    usleep(200000);
    if (atomic_load(&phase_hits)) fail("writer got in past a writer");
    leave_write(&lk, &writers);
    join(tw, NW + 1);
    if (atomic_load(&phase_hits) != NW + 1) fail("queued writers not all granted");
    printf("rwlock671: phase 3 writers-behind-writer %s\n", atomic_load(&fails) ? "FAIL" : "ok");

    /* phase 4 */
    pthread_rwlock_init(&lk2, 0);
    spawn(tr, NR, s_reader);
    spawn(tw, NW, s_writer);
    join(tr, NR); join(tw, NW);
    if (pthread_rwlock_destroy(&lk2)) fail("destroy: still busy");
    if (pthread_rwlock_trywrlock(&lk)) fail("lock not free at the end");
    else pthread_rwlock_unlock(&lk);
    printf("rwlock671: phase 4 stress (%d rounds, %ld writes) %s\n", rounds, shared_val, atomic_load(&fails) ? "FAIL" : "ok");

    if (atomic_load(&fails)) { printf("rwlock671: %d failures\n", atomic_load(&fails)); return 1; }
    printf("rwlock671: ok\n");
    return 0;
}
