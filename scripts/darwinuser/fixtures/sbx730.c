// 10.INIX-730: the two inputs SecTranslocateURLShouldRunTranslocated decides on, asked directly, so the Mac and dxrun can be compared
// input by input (10.INIX-726 traced the decision to fstatfs, Quarantine call 82 and Sandbox call 2, with no Mach look-up).
// Apple's published libsecurity_translocate (SecTranslocateShared.cpp, SecTranslocateUtilities.cpp) names them:
//   - the quarantine of the path, read through its descriptor (qtn_file_init_with_fd, qtn_file_get_flags; libquarantine.tbd);
//   - the sandbox approval policy of the path for "file-read-data" (sandbox_query_approval_policy_for_path; libsystem_sandbox.tbd):
//     rv < 0 = no policy, rv == 0 with an approval = protected, rv > 0 = protected; protected + translocate = EPERM.
// Prints one line per input per path. The same Linux-built binary runs on the Mac (oracle730.sh) and under dxrun (live730.py).
//   sbx730 PATH...
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <unistd.h>

typedef struct _qtn_file_s *qtn_file_t;
extern qtn_file_t _qtn_file_alloc(void);
extern int _qtn_file_init_with_fd(qtn_file_t, int);
extern uint32_t _qtn_file_get_flags(qtn_file_t);
extern void _qtn_file_free(qtn_file_t);
extern int sandbox_query_approval_policy_for_path(const char *operation, const char *path, char **approval);

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: sbx730 PATH...\n"); return 2; }
    for (int i = 1; i < argc; i++) {
        const char *p = argv[i];
        printf("path %d:\n", i);
        int fd = open(p, O_RDONLY);
        if (fd < 0) { printf("  open: errno %d\n", errno); continue; }
        struct statfs sf;
        if (fstatfs(fd, &sf) == 0) printf("  fstatfs: type %s, read-only %d, quarantine-mount %d\n", sf.f_fstypename, !!(sf.f_flags & MNT_RDONLY), !!(sf.f_flags & MNT_QUARANTINE));
        else printf("  fstatfs: errno %d\n", errno);
        qtn_file_t q = _qtn_file_alloc();
        int r = q ? _qtn_file_init_with_fd(q, fd) : -1;
        if (r == 0) printf("  quarantine: flags 0x%04x\n", _qtn_file_get_flags(q));
        else printf("  quarantine: none (%d)\n", r);
        if (q) _qtn_file_free(q);
        close(fd);
        char *approval = NULL; errno = 0;
        int rv = sandbox_query_approval_policy_for_path("file-read-data", p, &approval);
        printf("  sandbox approval policy: rv %d errno %d approval %s\n", rv, rv < 0 ? errno : 0, approval ? "set" : "none");
        if (approval) free(approval);
    }
    return 0;
}
