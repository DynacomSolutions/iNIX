#!/bin/bash
# 10.INIX-850: pid_suspend / pid_resume on the Mac as an ordinary user and as root (runningboardd runs as root). The cargo probe
# (tests/pid_resume.rs) records the ordinary user: there pid_resume of a POSIX_SPAWN_START_SUSPENDED child is EPERM and the child stays
# stopped. This records the same calls as root, with `sudo -n` (skipped if the runner has no passwordless sudo). Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/darwinuser/pidresume850_mac.sh -f runner=xcode27
set -u
d=$(mktemp -d)
cat > "$d/p.c" <<'EOF'
#include <errno.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/wait.h>
#include <mach/mach.h>
extern int pid_suspend(int), pid_resume(int);
extern char **environ;
static char mark[256];
static int ran(void) { return access(mark, F_OK) == 0; }
static const char *r(int x) { static char b[8][16]; static int i; i = (i + 1) % 8; if (x == 0) return "0"; snprintf(b[i], 16, "-1/%d", errno); return b[i]; }
static int susp(pid_t p) {
    mach_port_t t; if (task_name_for_pid(mach_task_self(), p, &t)) return -9;
    struct task_basic_info_64 bi; mach_msg_type_number_t c = TASK_BASIC_INFO_64_COUNT;
    int k = task_info(t, TASK_BASIC_INFO_64, (task_info_t)&bi, &c); mach_port_deallocate(mach_task_self(), t);
    return k ? -k : bi.suspend_count;
}
int main(int argc, char **argv) {
    if (argc > 1) { FILE *f = fopen(argv[1], "w"); if (f) fclose(f); sleep(20); return 0; }
    snprintf(mark, sizeof mark, "/tmp/pr850-%d-%d", getuid(), getpid()); unlink(mark);
    char *av[] = { argv[0], mark, 0 };
    posix_spawnattr_t a; posix_spawnattr_init(&a); posix_spawnattr_setflags(&a, POSIX_SPAWN_START_SUSPENDED);
    pid_t p; if (posix_spawn(&p, argv[0], 0, &a, av, environ)) { puts("spawn failed"); return 1; }
    usleep(500000);
    printf("uid %d ; ran before %d count %d", getuid(), ran(), susp(p));
    const char *a1 = r(pid_resume(p)); usleep(500000);
    printf(" ; resume %s ran %d count %d", a1, ran(), susp(p));
    if (!ran()) { kill(p, SIGCONT); usleep(300000); printf(" ; after SIGCONT ran %d count %d", ran(), susp(p)); }
    if (!ran()) { mach_port_t t; if (task_for_pid(mach_task_self(), p, &t) == 0) { int k = task_resume(t); usleep(500000); printf(" ; task_resume kr %d ran %d count %d", k, ran(), susp(p)); } else printf(" ; task_for_pid failed"); }
    const char *s1 = r(pid_suspend(p)); int c1 = susp(p); const char *s2 = r(pid_suspend(p)); int c2 = susp(p);
    const char *q1 = r(pid_resume(p)); int c3 = susp(p); const char *q2 = r(pid_resume(p)); int c4 = susp(p);
    printf(" ; suspend %s count %d ; again %s count %d ; resume %s count %d ; again %s count %d", s1, c1, s2, c2, q1, c3, q2, c4);
    int st; printf(" ; waitpid %d", waitpid(p, &st, WNOHANG | WUNTRACED | WCONTINUED));
    printf(" ; resume 1 %s ; resume 99999 %s\n", r(pid_resume(1)), r(pid_resume(99999)));
    kill(p, SIGKILL); waitpid(p, &st, 0); unlink(mark);
    return 0;
}
EOF
clang -O1 -o "$d/p" "$d/p.c" || exit 1
codesign -s - -f "$d/p" 2>/dev/null
sw_vers -productVersion
echo "PIDRESUME850 user: $("$d/p")"
if sudo -n true 2>/dev/null; then echo "PIDRESUME850 root: $(sudo -n "$d/p")"; else echo "PIDRESUME850 root: no passwordless sudo"; fi
rm -rf "$d"
