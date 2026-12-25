/* 10.INIX-902: what dxrun does with Darwin's /tmp, /var/tmp, a long local socket path and a suspended child (scripts/darwinuser/selftest_tmp902.py).
 *   tmp902 files TAG     write TAG into /tmp, /var/tmp, /private/tmp and /private/var/tmp, then list the run folder from a child
 *   tmp902 executable-path EXPECTED LINK   check the executable path and resolve an ordinary symlink
 *   tmp902 sun TAG       bind and connect a local socket whose host path is longer than sun_path (108 bytes)
 *   tmp902 gdb           posix_spawn a POSIX_SPAWN_START_SUSPENDED child (DXRUN_TASKPORTS=1), print its pid, wait SECONDS (argv[2])
 *   tmp902 env           10.INIX-922: print PATH, TMPDIR and confstr's temp directory; run `cat` by name (posix_spawnp) on a file in them, and a shell child */
#include <spawn.h>
#include <libproc.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <fcntl.h>
extern char **environ;

static int sh(const char *script)
{
    pid_t p = 0; char *av[] = {"sh", "-c", (char *)script, 0};
    if (posix_spawn(&p, "/bin/sh", 0, 0, av, environ)) return -1;
    int st = 0; waitpid(p, &st, 0); return st;
}

static int executable_path(const char *expected, const char *link)
{
    char executable[PATH_MAX], canonical[PATH_MAX], process[PROC_PIDPATHINFO_MAXSIZE], descriptor[PATH_MAX];
    uint32_t size = sizeof executable;
    if (_NSGetExecutablePath(executable, &size) || strcmp(executable, expected)) {
        fprintf(stderr, "_NSGetExecutablePath did not return %s\n", expected);
        return 1;
    }
    if (proc_pidpath(getpid(), process, sizeof process) <= 0 || strcmp(process, expected)) {
        fprintf(stderr, "proc_pidpath did not return %s\n", expected);
        return 1;
    }
    int fd = open(executable, O_RDONLY);
    if (fd < 0 || fcntl(fd, F_GETPATH, descriptor) < 0 || strcmp(descriptor, expected)) {
        fprintf(stderr, "F_GETPATH did not return %s\n", expected);
        return 1;
    }
    close(fd);
    if (!realpath(executable, canonical)) {
        perror("realpath");
        return 1;
    }
    if (strcmp(canonical, expected)) {
        fprintf(stderr, "realpath returned %s, expected %s\n", canonical, expected);
        return 1;
    }
    if (!realpath(link, canonical) || strcmp(canonical, expected)) {
        fprintf(stderr, "realpath did not resolve %s to %s\n", link, expected);
        return 1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    setvbuf(stdout, 0, _IOLBF, 0);
    if (!strcmp(argv[1], "executable-path") && argc == 4)
        return executable_path(argv[2], argv[3]);
    if (!strcmp(argv[1], "files") && argc > 2) {
        static const char *const dirs[] = {"/tmp", "/var/tmp", "/private/tmp", "/private/var/tmp"};
        for (int i = 0; i < 4; i++) {
            char p[300]; snprintf(p, sizeof p, "%s/%s-%d", dirs[i], argv[2], i);
            FILE *f = fopen(p, "w"); if (!f) { printf("open %s failed: %d\n", p, errno); return 1; }
            fputs("hi\n", f); fclose(f);
        }
        printf("wrote 4 files\n");
        sh("echo tmp=$DXRUN_TMP; ls -1 $DXRUN_TMP; echo --tmp; ls -1 $DXRUN_TMP/tmp; echo --var-tmp; ls -1 $DXRUN_TMP/var-tmp; echo --end");
        return 0;
    }
    if (!strcmp(argv[1], "env")) {
        const char *pa = getenv("PATH"), *td = getenv("TMPDIR"); char cs[1024] = "";
        confstr(_CS_DARWIN_USER_TEMP_DIR, cs, sizeof cs);
        printf("PATH=%s\nTMPDIR=%s\nconfstr=%s\n", pa ? pa : "(unset)", td ? td : "(unset)", cs);
        char f[1200]; snprintf(f, sizeof f, "%s/tmp902-env-%d", td && *td ? td : cs, getpid());
        int fd = open(f, O_CREAT | O_WRONLY, 0600); if (fd >= 0) close(fd);
        pid_t c; char *cat[] = {"cat", f, 0}; int st = -1;
        int r = posix_spawnp(&c, "cat", 0, 0, cat, environ);
        if (!r) waitpid(c, &st, 0);
        printf("file_made %d cat_by_name spawn %d exit %d\n", fd >= 0, r, WIFEXITED(st) ? WEXITSTATUS(st) : -1);
        unlink(f);
        sh("echo child PATH=$PATH; echo child TMPDIR=$TMPDIR");
        return 0;
    }
    if (!strcmp(argv[1], "sun") && argc > 2) {
        char dir[200], path[300]; memset(dir, 0, sizeof dir);
        snprintf(dir, sizeof dir, "/tmp/%s-", argv[2]); size_t l = strlen(dir); memset(dir + l, 'x', 80 - l); dir[80] = 0;
        if (mkdir(dir, 0700)) { printf("mkdir failed: %d\n", errno); return 1; }
        snprintf(path, sizeof path, "%s/s.sock", dir);
        struct sockaddr_un a; memset(&a, 0, sizeof a); a.sun_family = AF_UNIX; strncpy(a.sun_path, path, sizeof a.sun_path - 1);
        int s = socket(AF_UNIX, SOCK_STREAM, 0), c = socket(AF_UNIX, SOCK_STREAM, 0);
        int b = bind(s, (struct sockaddr *)&a, sizeof a), be = errno;
        int ls = listen(s, 1);
        int cn = connect(c, (struct sockaddr *)&a, sizeof a), ce = errno;
        printf("path %zu bytes; bind %d (errno %d), listen %d, connect %d (errno %d)\n", strlen(path), b, b ? be : 0, ls, cn, cn ? ce : 0);
        return b || ls || cn;
    }
    if (!strcmp(argv[1], "gdb") && argc > 2) {
        pid_t pid = 0; posix_spawnattr_t a; posix_spawnattr_init(&a); posix_spawnattr_setflags(&a, 0x80 /* POSIX_SPAWN_START_SUSPENDED */);
        char *av[] = {"sh", "-c", "exit 0", 0};
        int r = posix_spawn(&pid, "/bin/sh", 0, &a, av, environ);
        printf("spawn %d pid %d\n", r, (int)pid);
        sleep((unsigned)atoi(argv[2]));
        return 0;
    }
    return 2;
}
