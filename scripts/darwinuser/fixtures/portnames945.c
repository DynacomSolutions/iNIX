// 10.INIX-945: does a long-lived dxrun process keep Mach port names it no longer needs?
// dxrun's port table has 65536 entries per process (mach.c MAXPORTS); a name that is never freed is lost for good, and the process dies with
// "dxrun: fatal: out of Mach port names" when the table is full. mach_port_names answers empty here, so the probe allocates a fresh receive
// right and reads its name: the index (name >> 8) is the lowest free entry, so it stays flat while every entry is given back.
//   portnames945 [N] [MAXGROW]   runs N rounds of each kind of work (N / 5 for fork and spawn, which are slow), prints one line per kind and
//   "portnames945: ok" (exit 0) when no kind grew the table by more than MAXGROW entries (default 8), else "portnames945: LEAK kind" (exit 1).
//   Dispatch runs twice, and only the second round is checked: the first one makes the workqueue threads, which stay parked for reuse. A thread
//   that ended can still be on its way out when the probe runs, so the probe is repeated for up to 10 s until the table is back within MAXGROW.
#include <dispatch/dispatch.h>
#include <mach/mach.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static int probe(void)
{
    mach_port_t p = MACH_PORT_NULL;
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p) != KERN_SUCCESS) return -1;
    int i = (int)(p >> 8);
    mach_port_mod_refs(mach_task_self(), p, MACH_PORT_RIGHT_RECEIVE, -1);
    return i;
}
static void *nothing(void *a) { return a; }
static volatile long sink;
static void work(void *a) { (void)a; __atomic_add_fetch(&sink, 1, __ATOMIC_RELAXED); }

static void k_thread(int n) { for (int i = 0; i < n; i++) { pthread_t t; if (!pthread_create(&t, NULL, nothing, NULL)) pthread_join(t, NULL); } }
static void k_detached(int n) { for (int i = 0; i < n; i++) { pthread_t t; if (!pthread_create(&t, NULL, nothing, NULL)) pthread_detach(t); usleep(2000); } }
static void k_port(int n) { for (int i = 0; i < n; i++) { mach_port_t p; if (!mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p)) mach_port_mod_refs(mach_task_self(), p, MACH_PORT_RIGHT_RECEIVE, -1); } }
static void k_sendright(int n)
{
    for (int i = 0; i < n; i++) {
        mach_port_t p;
        if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p)) continue;
        mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND);
        mach_port_deallocate(mach_task_self(), p);
        mach_port_mod_refs(mach_task_self(), p, MACH_PORT_RIGHT_RECEIVE, -1);
    }
}
static void k_dispatch(int n)
{
    dispatch_group_t g = dispatch_group_create();
    for (int i = 0; i < n; i++) { dispatch_group_async_f(g, dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), NULL, work); if (i % 64 == 63) dispatch_group_wait(g, DISPATCH_TIME_FOREVER); }
    dispatch_group_wait(g, DISPATCH_TIME_FOREVER);
}
static void k_fork(int n)
{
    for (int i = 0; i < n; i++) { pid_t p = fork(); if (p == 0) _exit(0); if (p > 0) { int st; waitpid(p, &st, 0); } }
}
static void k_spawn(int n, char *self)
{
    char *av[] = { self, "child", NULL };
    for (int i = 0; i < n; i++) { pid_t p; if (!posix_spawn(&p, self, NULL, NULL, av, environ)) { int st; waitpid(p, &st, 0); } }
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "child")) return 0;
    int n = argc > 1 ? atoi(argv[1]) : 200, grow = argc > 2 ? atoi(argv[2]) : 8, rc = 0;
    static const char *names[] = { "dispatch", "port", "sendright", "thread", "detached", "fork", "spawn" };
    k_dispatch(n); /* warm-up: the workqueue threads stay */
    for (int k = 0; k < 7; k++) {
        int before = probe(), rounds = k >= 5 ? (n / 5 > 5 ? n / 5 : 5) : n;
        switch (k) { case 0: k_dispatch(n); break; case 1: k_port(n); break; case 2: k_sendright(n); break; case 3: k_thread(n); break;
                     case 4: k_detached(n); break; case 5: k_fork(rounds); break; default: k_spawn(rounds, argv[0]); }
        int after = probe();
        for (int i = 0; i < 50 && after - before > grow; i++) { usleep(200000); after = probe(); }
        printf("%s: %d rounds, table index before %d after %d\n", names[k], rounds, before, after);
        if (after < 0 || after - before > grow) { printf("portnames945: LEAK %s\n", names[k]); rc = 1; }
    }
    if (!rc) printf("portnames945: ok\n");
    return rc;
}
