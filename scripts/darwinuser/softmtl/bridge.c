/* 10.INIX-710: softmtl's side of the GPU bridge (wire: mtlwire.h; host: mtlhost.c). INIX_SOFTMTL_GPU=DIR names the directory with
 * mtlhost's FIFOs; without it softmtl runs no shaders, as in 10.INIX-692. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#endif
#include "bridge.h"
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
enum { SMB_UNTRIED, SMB_OFF, SMB_CONNECTED, SMB_FAILED };
static _Atomic int state;
static int wfd = -1, rfd = -1;
#ifdef __APPLE__
static int fd_nosigpipe;
#endif
static char hostdev[256];
static uint64_t *freeq; static size_t nfree, capfree;
static _Atomic uint32_t ids[8];

uint32_t smb_id(int kind) { return atomic_fetch_add(&ids[kind & 7], 1) + 1; }

static int wr(const void *p, size_t n) { const char *c = p; while (n) { ssize_t k = write(wfd, c, n); if (k <= 0) { if (k < 0 && errno == EINTR) continue; return -1; } c += k; n -= (size_t)k; } return 0; }
static int rd(void *p, size_t n) { char *c = p; while (n) { ssize_t k = read(rfd, c, n); if (k <= 0) { if (k < 0 && errno == EINTR) continue; return -1; } c += k; n -= (size_t)k; } return 0; }

static int write_request(const struct mw_hdr *h, const void *p, size_t n, const void *p2, size_t n2)
{
    return wr(h, sizeof *h) || (n && wr(p, n)) || (n2 && wr(p2, n2));
}

// Linux and dxrun report both pending masks through sigpending().
static int thread_sigpipe_pending(void)
{
    sigset_t pending;
    if (sigpending(&pending) < 0) return -1;
    if (!sigismember(&pending, SIGPIPE)) return 0;

    FILE *status = fopen("/proc/thread-self/status", "r");
    if (!status) return -1;
    int result = -1;
    char line[256];
    while (fgets(line, sizeof line, status)) {
        unsigned long long mask;
        if (sscanf(line, "SigPnd: %16llx", &mask) == 1) {
            // SIGPIPE is signal 13 in both Linux and Darwin.
            result = (mask & (1ULL << (SIGPIPE - 1))) != 0;
            break;
        }
    }
    fclose(status);
    return result;
}

static int send_request(const struct mw_hdr *h, const void *p, size_t n, const void *p2, size_t n2)
{
#ifdef __APPLE__
    if (fd_nosigpipe < 0) return -1;
    if (fd_nosigpipe > 0) return write_request(h, p, n, p2, n2);
#endif
    sigset_t pipe_signal, previous;
    sigemptyset(&pipe_signal);
    sigaddset(&pipe_signal, SIGPIPE);
    if (pthread_sigmask(SIG_BLOCK, &pipe_signal, &previous) != 0) return -1;

    int thread_pending = thread_sigpipe_pending();
    // If the pending checks fail, skip the write so we cannot drain someone else's signal.
    int result = thread_pending < 0 ? -1 : write_request(h, p, n, p2, n2);
    // A pre-existing thread SIGPIPE coalesces with the one from write().
    if (thread_pending == 0 && result && errno == EPIPE) {
        // Linux dequeues the writer's SIGPIPE before a pending process SIGPIPE.
#ifdef __APPLE__
        // dxrun maps sigwait to Linux rt_sigtimedwait. The FIFO sent a blocked signal.
        int signal_number;
        while (sigwait(&pipe_signal, &signal_number) == EINTR) {}
#else
        const struct timespec nowait = {0};
        while (sigtimedwait(&pipe_signal, NULL, &nowait) < 0 && errno == EINTR) {}
#endif
    }
    pthread_sigmask(SIG_SETMASK, &previous, NULL);
    return result;
}

static int call_locked(uint32_t op, const void *p, size_t n, const void *p2, size_t n2, void **rep, size_t *rn)
{
    struct mw_hdr h = { op, 0, n + n2 };
    struct mw_rep r;
    if (send_request(&h, p, n, p2, n2) || rd(&r, sizeof r)) goto lost;
    char *b = malloc(r.len + 1); if (!b) goto lost;
    if (r.len && rd(b, r.len)) { free(b); goto lost; }
    b[r.len] = 0;
    if (rep) { *rep = b; if (rn) *rn = r.len; } else free(b);
    return r.status;
lost:
    fprintf(stderr, "softmtl: gpu: the bridge to mtlhost is lost; no more GPU work runs\n");
    state = SMB_FAILED; if (rep) { *rep = strdup("bridge lost"); if (rn) *rn = strlen(*rep); }
    return -1;
}

static void flush_free_locked(void)
{
    if (!nfree || state != SMB_CONNECTED) return;
    uint64_t *q = freeq; size_t n = nfree; freeq = NULL; nfree = capfree = 0;
    call_locked(MW_FREE, q, n * 8, NULL, 0, NULL, NULL);
    free(q);
}

static int bridge_state(void)
{
    int current = state;
    if (current != SMB_UNTRIED) return current;
    pthread_mutex_lock(&mu);
    if (state == SMB_UNTRIED) {
        const char *dir = getenv("INIX_SOFTMTL_GPU");
        if (dir && *dir) {
            char req[1024], resp[1024];
            snprintf(req, sizeof req, "%s/req", dir); snprintf(resp, sizeof resp, "%s/resp", dir);
            wfd = open(req, O_WRONLY); rfd = wfd >= 0 ? open(resp, O_RDONLY) : -1;
            if (wfd < 0 || rfd < 0) {
                fprintf(stderr, "softmtl: gpu: cannot open %s or %s: %s\n", req, resp, strerror(errno));
                state = SMB_FAILED;
            }
            else {
#ifdef __APPLE__
                // XNU may send SIGPIPE to another thread. dxrun accepts SET but reports 0 on GET.
                fd_nosigpipe = fcntl(wfd, F_SETNOSIGPIPE, 1);
                if (fd_nosigpipe == 0) fd_nosigpipe = fcntl(wfd, F_GETNOSIGPIPE);
#endif
                void *b = NULL; size_t n = 0;
                if (call_locked(MW_HELLO, NULL, 0, NULL, 0, &b, &n) == 0) { snprintf(hostdev, sizeof hostdev, "%s", (char *)b); fprintf(stderr, "softmtl: gpu: bridge to mtlhost on %s\n", hostdev); state = SMB_CONNECTED; }
                else state = SMB_FAILED;
                free(b);
            }
        } else state = SMB_OFF;
    }
    current = state;
    pthread_mutex_unlock(&mu);
    return current;
}

int smb_on(void) { return bridge_state() == SMB_CONNECTED; }
int smb_configured(void) { return bridge_state() != SMB_OFF; }

const char *smb_device(void) { return hostdev; }

int smb_call2(uint32_t op, const void *p, size_t n, const void *p2, size_t n2, void **rep, size_t *rn)
{
    if (!smb_on()) { if (rep) { *rep = strdup("no GPU bridge"); if (rn) *rn = strlen(*rep); } return -1; }
    pthread_mutex_lock(&mu);
    int s;
    if (state != SMB_CONNECTED) { if (rep) { *rep = strdup("bridge lost"); if (rn) *rn = strlen(*rep); } s = -1; }
    else { flush_free_locked(); s = state == SMB_CONNECTED ? call_locked(op, p, n, p2, n2, rep, rn) : -1; }
    pthread_mutex_unlock(&mu);
    return s;
}
int smb_call(uint32_t op, const void *p, size_t n, void **rep, size_t *rn) { return smb_call2(op, p, n, NULL, 0, rep, rn); }

int smb_fn(const void *p, size_t n, void **rep, size_t *rn)
{
    *rep = NULL;
    *rn = 0;
    /* Legacy hosts reject the opcode before creating a function. */
    char unsupported[32];
    int len = snprintf(unsupported, sizeof unsupported, "unknown request %u", (unsigned)MW_FN_V2);
    int status = smb_call(MW_FN_V2, p, n, rep, rn);
    int legacy = status == -1 && *rep && *rn == (size_t)len && !memcmp(*rep, unsupported, *rn);
    if (legacy) {
        free(*rep);
        *rep = NULL;
        *rn = 0;
        status = smb_call(MW_FN, p, n, rep, rn);
    }
    if (status) return status;

    struct mw_fninfo info;
    size_t stride = legacy ? sizeof(struct mw_argbuf) : sizeof(struct mw_argbuf_v2);
    if (*rn < sizeof info) goto invalid;
    memcpy(&info, *rep, sizeof info);
    if (info.nargbuf < 0 || info.nargbuf > 31 ||
        (size_t)info.nargbuf > (*rn - sizeof info) / stride) goto invalid;
    const char *records = (const char *)*rep + sizeof info;
    int capacity = legacy ? MW_ARGBUF_ENTRIES : MW_ARGBUF_V2_ENTRIES;
    for (int i = 0; i < info.nargbuf; i++) {
        int32_t nid;
        memcpy(&nid, records + i * stride + offsetof(struct mw_argbuf, nid), sizeof nid);
        if (nid < 0 || nid > capacity) goto invalid;
    }
    size_t old_end = sizeof info + info.nargbuf * stride;
    size_t tail = *rn - old_end;
    const char *table = (const char *)*rep + old_end;
    size_t left = tail;
    const size_t widths[] = { sizeof(struct mw_fnarg), sizeof(struct mw_fnmember) };
    for (size_t i = 0; i < sizeof widths / sizeof *widths && left; i++) {
        int32_t count;
        if (left < sizeof count) goto invalid;
        memcpy(&count, table, sizeof count);
        if (count < 0 || (size_t)count > (left - sizeof count) / widths[i]) goto invalid;
        size_t bytes = sizeof count + (size_t)count * widths[i];
        table += bytes;
        left -= bytes;
    }
    if (left) goto invalid;
    if (!legacy || !info.nargbuf) return 0;

    size_t new_end = sizeof info + info.nargbuf * sizeof(struct mw_argbuf_v2);
    char *expanded = malloc(new_end + tail + 1);
    if (!expanded) {
        free(*rep);
        *rep = NULL;
        *rn = 0;
        return -1;
    }
    memcpy(expanded, &info, sizeof info);
    for (int i = 0; i < info.nargbuf; i++) {
        struct mw_argbuf old;
        memcpy(&old, records + i * stride, sizeof old);
        struct mw_argbuf_v2 a = { .slot = old.slot, .length = old.length, .nid = old.nid };
        memcpy(a.ids, old.ids, sizeof old.ids);
        memcpy(a.offs, old.offs, sizeof old.offs);
        memcpy(a.kinds, old.kinds, sizeof old.kinds);
        memcpy(expanded + sizeof info + i * sizeof a, &a, sizeof a);
    }
    memcpy(expanded + new_end, (const char *)*rep + old_end, tail + 1);
    free(*rep);
    *rep = expanded;
    *rn = new_end + tail;
    return 0;

invalid:
    free(*rep);
    *rep = strdup("invalid function reflection");
    *rn = *rep ? strlen(*rep) : 0;
    return -1;
}

int smb_rpipe(const void *p, size_t n, const struct mw_blend secondary[MW_SECONDARY_COLORS], void **rep, size_t *rn)
{
    for (int i = 0; i < MW_SECONDARY_COLORS; i++) {
        if (secondary[i].set && (secondary[i].enabled || secondary[i].mask != 0xf)) {
            /* A legacy host rejects this opcode. Retrying with MW_RPIPE would discard state. */
            return smb_call2(MW_RPIPE_BLEND, p, n, secondary, MW_SECONDARY_COLORS * sizeof *secondary, rep, rn);
        }
    }
    return smb_call(MW_RPIPE, p, n, rep, rn);
}

void smb_free(uint32_t kind, uint32_t id)
{
    if (!id || state != SMB_CONNECTED) return;
    pthread_mutex_lock(&mu);
    if (nfree == capfree) { capfree = capfree ? capfree * 2 : 256; freeq = realloc(freeq, capfree * 8); }
    freeq[nfree++] = (uint64_t)kind | (uint64_t)id << 32;
    pthread_mutex_unlock(&mu);
}
