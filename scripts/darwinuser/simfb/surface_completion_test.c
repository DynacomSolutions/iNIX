#define _DEFAULT_SOURCE
#include <assert.h>
#include <pthread.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

// Let the producer advance only when capture reaches a wait. This removes
// timing assumptions about when a child runs relative to the capture attempt.
static int advance_fd = -1, ready_fd = -1;
static unsigned advances;

static void signal_peer(int fd)
{
    assert(write(fd, "x", 1) == 1);
}

static void wait_for_peer(int fd)
{
    char byte;
    assert(read(fd, &byte, 1) == 1);
}

static int capture_pause(const struct timespec *pause, struct timespec *remaining)
{
    if (advances) {
        advances--;
        signal_peer(advance_fd);
        wait_for_peer(ready_fd);
    }
    return nanosleep(pause, remaining);
}

#define nanosleep capture_pause
#include "../iosurf/surface_completion.h"
#undef nanosleep
#include "frame.h"
#include "../softmtl/bridge.h"
#include "../softmtl/surface_order.h"

struct surface {
    inix_surface_lock_word pixels_lock, completion;
    size_t width, height, stride;
    uint8_t pixels[64 * 64 * 4];
};

typedef struct surface *IOSurfaceRef;
typedef unsigned IOSurfaceLockOptions;
enum { KERN_SUCCESS = 0, kIOSurfaceLockReadOnly = 1, kIOSurfaceLockAvoidSync = 2 };

struct swch {
    IOSurfaceRef pending, front;
    unsigned long submitted, staged;
    double w, h2;
    uint64_t submit_ns, render_start_ns;
};

static struct swch *sw_live;
static unsigned capture_timeout;
static enum inix_surface_lock_result capture_result;

static size_t IOSurfaceGetWidth(IOSurfaceRef surface) { return surface->width; }
static size_t IOSurfaceGetHeight(IOSurfaceRef surface) { return surface->height; }
static size_t IOSurfaceGetBytesPerRow(IOSurfaceRef surface) { return surface->stride; }
static uint32_t IOSurfaceGetPixelFormat(IOSurfaceRef surface) { (void)surface; return 0x42475241; }
static uint32_t IOSurfaceGetID(IOSurfaceRef surface) { (void)surface; return 0; }
static size_t IOSurfaceGetAllocSize(IOSurfaceRef surface) { return surface->stride * surface->height; }
static void *IOSurfaceGetBaseAddress(IOSurfaceRef surface) { return surface->pixels; }
static void IOSurfaceUnlock(IOSurfaceRef surface, IOSurfaceLockOptions options, void *seed)
{
    assert(options == (kIOSurfaceLockReadOnly | kIOSurfaceLockAvoidSync) && !seed);
    inix_surface_unlock(&surface->pixels_lock);
}

static inline int IOSurfaceLock(IOSurfaceRef surface, IOSurfaceLockOptions options, void *seed)
{
    (void)options;
    (void)seed;
    return inix_surface_lock(&surface->pixels_lock, true, true, NULL, 0);
}

static inline int sw_lock_for_capture(IOSurfaceRef surface)
{
    capture_result = inix_surface_capture_lock(&surface->pixels_lock, &surface->completion, capture_timeout);
    return capture_result;
}

static void CFRelease(IOSurfaceRef surface) { (void)surface; }
static int sw_logn(unsigned long n) { (void)n; return 0; }
#define sfb_log(...) do { if (0) fprintf(stderr, __VA_ARGS__); } while (0)
#define TRACE(...) ((void)t, (void)p)
#include "swap_capture.h"
#undef TRACE
#undef sfb_log

static void inix_sfb_drain_captures(void);
#include "capture_shutdown.h"

static bool defer_publication;
static struct {
    struct sw_frame *frame;
    unsigned long number;
    uint64_t bucket, queued_at;
} staged[2];
static unsigned queued;
static unsigned reserved_slots;

static void sw_reserve_capture(void)
{
    assert(reserved_slots++ < 2);
}

static void sw_release_capture(void)
{
    assert(reserved_slots-- > 0);
}

static void publish_staged(void)
{
    assert(queued);
    sw_process_capture(staged[0].frame, staged[0].number, staged[0].bucket, staged[0].queued_at);
    staged[0] = staged[1];
    queued--;
    sw_release_capture();
}

static void sw_queue_capture(struct sw_frame *frame, unsigned long number, uint64_t bucket, uint64_t queued_at)
{
    assert(queued < 2);
    staged[queued].frame = frame;
    staged[queued].number = number;
    staged[queued].bucket = bucket;
    staged[queued].queued_at = queued_at;
    queued++;
    if (!defer_publication) publish_staged();
}

static void inix_sfb_drain_captures(void)
{
    assert(sw_capture_stopping && queued == 2);
    while (queued) publish_staged();
}

static enum inix_surface_lock_result capture_submit(struct surface *surface, unsigned timeout_ms,
                                                   unsigned long submit, uint64_t stamp)
{
    struct swch chain = { .front = surface, .submitted = submit, .w = surface->width, .h2 = surface->height, .submit_ns = stamp };
    capture_timeout = timeout_ms;
    capture_result = INIX_SURFACE_LOCKED;
    sw_live = &chain;
    assert(SFBSwapchainSwapBegin(&chain, 0, NULL) == 1);
    sw_live = NULL;
    assert(chain.staged == (capture_result == INIX_SURFACE_LOCKED ? submit : 0));
    return capture_result;
}

static enum inix_surface_lock_result capture(struct surface *surface, unsigned timeout_ms)
{
    return capture_submit(surface, timeout_ms, 2, 0);
}

static void check_frame(const char *path, uint8_t expected)
{
    FILE *file = fopen(path, "rb");
    uint32_t header[5];
    uint8_t pixels[16];
    assert(file);
    assert(fread(header, sizeof header, 1, file) == 1);
    assert(header[0] == 0x46424653);
    assert(fread(pixels, sizeof pixels, 1, file) == 1);
    assert(fgetc(file) == EOF);
    assert(fclose(file) == 0);
    for (size_t i = 0; i < sizeof pixels; i++) assert(pixels[i] == expected);
}

static void write_rows(struct surface *surface, unsigned offset, unsigned size, uint8_t colour)
{
    assert(inix_surface_lock(&surface->pixels_lock, false, false, surface->pixels,
                             IOSurfaceGetAllocSize(surface)) == INIX_SURFACE_LOCKED);
    memset(surface->pixels + offset, colour, size);
    inix_surface_unlock(&surface->pixels_lock);
}

static void check_surface_reuse(struct surface *surface, const char *path)
{
    defer_publication = true;
    assert(capture(surface, 0) == INIX_SURFACE_LOCKED);
    // SwapBegin has returned. The producer can reuse and release the original surface.
    write_rows(surface, 0, 16, 8);
    check_frame(path, 1);
    publish_staged();
    check_frame(path, 1);
    defer_publication = false;
}

static void check_numbered_frames(struct surface *surface, const char *dir, const char *last)
{
    char sample[1024], first[1024], second[1024], third[1024];
    assert(sw_path(sample, sizeof sample, dir, "10"));
    assert(sw_path(first, sizeof first, dir, "seq-0000000010"));
    assert(sw_path(second, sizeof second, dir, "seq-0000000011"));
    assert(sw_path(third, sizeof third, dir, "seq-0000000012"));

    write_rows(surface, 0, 16, 5);
    assert(capture_submit(surface, 0, 10, 0) == INIX_SURFACE_LOCKED);
    struct stat latest, numbered;
    assert(stat(last, &latest) == 0);
    assert(stat(sample, &numbered) == 0 && latest.st_ino == numbered.st_ino);
    assert(stat(first, &numbered) == 0 && latest.st_ino == numbered.st_ino);

    write_rows(surface, 0, 16, 6);
    assert(capture_submit(surface, 0, 11, 123) == INIX_SURFACE_LOCKED);
    assert(stat(last, &latest) == 0);
    assert(stat(second, &numbered) == 0 && latest.st_size == numbered.st_size + (off_t)sizeof(uint64_t));
    check_frame(sample, 5);
    check_frame(first, 5);
    check_frame(second, 6);

    // A stale sequence file forces an atomic rewrite. The oldest ring entry expires.
    assert(link(sample, third) == 0);
    write_rows(surface, 0, 16, 7);
    assert(capture_submit(surface, 0, 12, 0) == INIX_SURFACE_LOCKED);
    assert(access(first, F_OK) == -1);
    check_frame(sample, 5);
    check_frame(last, 7);
    check_frame(third, 7);
}

static void reap(pid_t child)
{
    int status;
    assert(waitpid(child, &status, 0) == child);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
}

static void check_publication_retry(struct surface *surface, const char *dir)
{
    char output[1024], last[1024], sample[1024];
    assert(snprintf(output, sizeof output, "%s/retry", dir) < (int)sizeof output);
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        assert(setenv("INIX_SFB_FRAME_DIR", output, 1) == 0);
        struct swch chain = { .front = surface, .submitted = 10, .w = 2, .h2 = 2 };
        sw_live = &chain;
        write_rows(surface, 0, 16, 10);
        assert(SFBSwapchainSwapBegin(&chain, 0, NULL) == 1);
        assert(mkdir(output, 0700) == 0);
        assert(sw_path(last, sizeof last, output, "last"));
        assert(sw_path(sample, sizeof sample, output, "10"));
        assert(access(last, F_OK) == -1 && errno == ENOENT);

        // The original snapshot survives reuse of the surface and a failed write.
        write_rows(surface, 0, 16, 11);
        assert(SFBSwapchainSwapBegin(&chain, 0, NULL) == 1);
        check_frame(last, 10);
        check_frame(sample, 10);

        char moved[1024];
        assert(snprintf(moved, sizeof moved, "%s/retry-moved", dir) < (int)sizeof moved);
        assert(rename(output, moved) == 0);
        chain.submitted = 11;
        assert(SFBSwapchainSwapBegin(&chain, 0, NULL) == 1);
        assert(rename(moved, output) == 0);

        // A retry reaching the writer after a newer capture cannot replace it.
        defer_publication = true;
        write_rows(surface, 0, 16, 12);
        chain.submitted = 12;
        assert(SFBSwapchainSwapBegin(&chain, 0, NULL) == 1);
        sw_reserve_capture();
        sw_queue_capture(NULL, 11, 0, 0);
        publish_staged();
        publish_staged();
        check_frame(last, 12);
        check_frame(sample, 10);
        _exit(0);
    }
    reap(child);
}

static void check_frame_sized(const char *path, size_t width, size_t height, size_t stride, uint8_t expected)
{
    FILE *file = fopen(path, "rb");
    uint32_t header[5];
    assert(file);
    assert(fread(header, sizeof header, 1, file) == 1);
    assert(header[0] == 0x46424653);
    assert(header[1] == width && header[2] == height && header[3] == stride);
    size_t total = height * stride;
    uint8_t *pixels = malloc(total);
    assert(pixels);
    assert(fread(pixels, 1, total, file) == total);
    assert(fgetc(file) == EOF);
    assert(fclose(file) == 0);
    for (size_t i = 0; i < total; i++) assert(pixels[i] == expected);
    free(pixels);
}

static void check_frame_pool(const char *dir)
{
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        char out[1024], last[1024];
        assert(snprintf(out, sizeof out, "%s/pool", dir) < (int)sizeof out);
        assert(mkdir(out, 0700) == 0);
        assert(setenv("INIX_SFB_FRAME_DIR", out, 1) == 0);
        assert(sw_path(last, sizeof last, out, "last"));

        struct surface surface = { .width = 2, .height = 2, .stride = 8 };
        atomic_init(&surface.pixels_lock, 0);
        atomic_init(&surface.completion, 0);

        // First capture allocates a pool slot and pixel buffer.
        defer_publication = true;
        write_rows(&surface, 0, 16, 0x21);
        assert(capture_submit(&surface, 0, 100, 0) == INIX_SURFACE_LOCKED);
        assert(queued == 1);
        struct sw_frame *first_slot = staged[0].frame;
        uint8_t *first_pixels = first_slot->pixels;
        size_t first_cap = first_slot->capacity;
        assert(first_slot >= sw_frame_pool && first_slot < sw_frame_pool + SW_FRAME_POOL_SLOTS);
        assert(first_pixels != NULL && first_cap >= 16);
        publish_staged();
        check_frame_sized(last, 2, 2, 8, 0x21);

        // Subsequent same-size captures reuse the exact same pooled slot and pixel buffer.
        for (unsigned long n = 101; n <= 105; n++) {
            uint8_t colour = (uint8_t)(0x30 + (n - 100));
            write_rows(&surface, 0, 16, colour);
            assert(capture_submit(&surface, 0, n, 0) == INIX_SURFACE_LOCKED);
            assert(queued == 1);
            assert(staged[0].frame == first_slot);
            assert(staged[0].frame->pixels == first_pixels);
            assert(staged[0].frame->capacity == first_cap);
            publish_staged();
            check_frame_sized(last, 2, 2, 8, colour);
        }

        // Two concurrent staged captures use two distinct pool slots and then reuse them cleanly.
        write_rows(&surface, 0, 16, 0x41);
        assert(capture_submit(&surface, 0, 106, 0) == INIX_SURFACE_LOCKED);
        write_rows(&surface, 0, 16, 0x42);
        assert(capture_submit(&surface, 0, 107, 0) == INIX_SURFACE_LOCKED);
        assert(queued == 2);
        struct sw_frame *slot_a = staged[0].frame;
        struct sw_frame *slot_b = staged[1].frame;
        uint8_t *pixels_a = slot_a->pixels;
        uint8_t *pixels_b = slot_b->pixels;
        assert(slot_a != slot_b && pixels_a != pixels_b);
        assert(slot_b >= sw_frame_pool && slot_b < sw_frame_pool + SW_FRAME_POOL_SLOTS);
        publish_staged();
        check_frame_sized(last, 2, 2, 8, 0x41);
        publish_staged();
        check_frame_sized(last, 2, 2, 8, 0x42);

        // Growing dimensions reallocates the buffer cleanly and preserves exact pixels.
        surface.width = 16;
        surface.height = 16;
        surface.stride = 64;
        write_rows(&surface, 0, 16 * 64, 0x5a);
        assert(capture_submit(&surface, 0, 108, 0) == INIX_SURFACE_LOCKED);
        assert(queued == 1);
        struct sw_frame *grown_slot = staged[0].frame;
        uint8_t *grown_pixels = grown_slot->pixels;
        assert(grown_slot->capacity >= 16 * 64);
        publish_staged();
        check_frame_sized(last, 16, 16, 64, 0x5a);

        // Next same-size larger capture reuses the grown allocation without reallocation.
        write_rows(&surface, 0, 16 * 64, 0x6b);
        assert(capture_submit(&surface, 0, 109, 0) == INIX_SURFACE_LOCKED);
        assert(queued == 1);
        assert(staged[0].frame == grown_slot);
        assert(staged[0].frame->pixels == grown_pixels);
        publish_staged();
        check_frame_sized(last, 16, 16, 64, 0x6b);

        // All pool slots are returned after drain.
        for (int i = 0; i < SW_FRAME_POOL_SLOTS; i++) assert(!sw_frame_pool_in_use[i]);
        defer_publication = false;
        _exit(0);
    }
    reap(child);
}

static void check_shutdown_drain(struct surface *surface, const char *dir)
{
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        alarm(5);
        assert(sw_install_stop_handler());
        defer_publication = true;
        write_rows(surface, 0, 16, 60);
        assert(capture_submit(surface, 0, 60, 0) == INIX_SURFACE_LOCKED);
        write_rows(surface, 0, 16, 200);
        assert(capture_submit(surface, 0, 200, 0) == INIX_SURFACE_LOCKED);
        assert(queued == 2);
        // The signal can interrupt a producer holding the admission lock.
        pthread_mutex_lock(&sw_capture_admission);
        assert(raise(SIGTERM) == 0);
        pthread_mutex_unlock(&sw_capture_admission);
        for (;;) pause();
    }
    int status;
    assert(waitpid(child, &status, 0) == child);
    assert(WIFSIGNALED(status) && WTERMSIG(status) == SIGTERM);
    const char *tags[] = { "60", "seq-0000000060", "200", "seq-0000000200", "last" };
    for (unsigned i = 0; i < sizeof tags / sizeof *tags; i++) {
        char path[1024];
        assert(snprintf(path, sizeof path, "%s/sfbframe-%d-%s.raw", dir, child, tags[i]) < (int)sizeof path);
        check_frame(path, i < 2 ? 60 : 200);
    }
}

static void check_pending_writes(struct surface *surface, const char *path)
{
    int advance[2], ready[2];
    assert(pipe(advance) == 0 && pipe(ready) == 0);
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        close(advance[1]);
        close(ready[0]);
        assert(inix_metal_write_begin(&surface->completion));
        assert(inix_metal_write_begin(&surface->completion));
        signal_peer(ready[1]);

        wait_for_peer(advance[0]);
        write_rows(surface, 0, 8, 2);
        inix_metal_write_end(&surface->completion, true);
        signal_peer(ready[1]);

        wait_for_peer(advance[0]);
        write_rows(surface, 8, 8, 2);
        inix_metal_write_end(&surface->completion, true);
        signal_peer(ready[1]);
        _exit(0);
    }
    close(advance[0]);
    close(ready[1]);
    wait_for_peer(ready[0]);

    // The producer is alive and has registered writes before touching pixels.
    uint64_t start = inix_surface_monotonic_ms();
    assert(capture(surface, 20) == INIX_SURFACE_BUSY);
    assert(inix_surface_monotonic_ms() - start >= 20);
    check_frame(path, 1);

    advance_fd = advance[1];
    ready_fd = ready[0];
    advances = 2;
    assert(capture(surface, INIX_METAL_WRITE_TIMEOUT_MS) == INIX_SURFACE_LOCKED);
    assert(advances == 0);
    check_frame(path, 2);
    reap(child);
    close(advance[1]);
    close(ready[0]);
}

static void check_abandoned_write(struct surface *surface, const char *path)
{
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        assert(inix_metal_write_begin(&surface->completion));
        write_rows(surface, 0, 8, 3);
        _exit(0);
    }
    siginfo_t info = {0};
    assert(waitid(P_PID, child, &info, WEXITED | WNOWAIT) == 0);
    assert(info.si_pid == child && info.si_code == CLD_EXITED && info.si_status == 0);
    assert(capture(surface, 0) == INIX_SURFACE_INCOMPLETE);
    check_frame(path, 2);
    reap(child);
    assert(capture(surface, 0) == INIX_SURFACE_INCOMPLETE);
    check_frame(path, 2);
}

static void check_bridge_loss(struct surface *surface, const char *dir, const char *path, bool exit_before_write)
{
    char req[1024], resp[1024];
    assert(snprintf(req, sizeof req, "%s/req", dir) < (int)sizeof req);
    assert(snprintf(resp, sizeof resp, "%s/resp", dir) < (int)sizeof resp);
    assert(mkfifo(req, 0600) == 0 && mkfifo(resp, 0600) == 0);
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        int in = open(req, O_RDONLY);
        assert(in >= 0);
        int out = open(resp, O_WRONLY);
        assert(out >= 0);
        struct mw_hdr request;
        struct mw_rep hello = {0};
        assert(read(in, &request, sizeof request) == sizeof request && request.op == MW_HELLO);
        assert(write(out, &hello, sizeof hello) == sizeof hello);
        if (!exit_before_write)
            assert(read(in, &request, sizeof request) == sizeof request && request.op == MW_RUN);
        _exit(0);
    }

    assert(setenv("INIX_SOFTMTL_GPU", dir, 1) == 0);
    assert(smb_on());
    if (exit_before_write) reap(child);
    assert(inix_metal_write_begin(&surface->completion));
    void *reply = NULL;
    assert(smb_call(MW_RUN, NULL, 0, &reply, NULL) == -1);
    assert(reply && !strcmp(reply, "bridge lost"));
    free(reply);
    write_rows(surface, 0, 8, 5);
    inix_metal_write_end(&surface->completion, false);
    if (!exit_before_write) reap(child);
    assert(!smb_on() && smb_configured());
    assert(capture(surface, 0) == INIX_SURFACE_INCOMPLETE);
    check_frame(path, 4);

    // A render encoded after bridge loss still reserves its attachment and fails.
    assert(inix_metal_write_begin(&surface->completion));
    inix_metal_write_end(&surface->completion, smb_call(MW_RUN, NULL, 0, NULL, NULL) == 0);
    assert(capture(surface, 0) == INIX_SURFACE_INCOMPLETE);
    check_frame(path, 4);
    assert(unlink(req) == 0 && unlink(resp) == 0);
}

enum pipe_source { PIPE_NONE, PIPE_PROCESS, PIPE_THREAD };

static void check_broken_fifo(struct surface *surface, const char *dir, const char *path, enum pipe_source source)
{
    pid_t producer = fork();
    assert(producer >= 0);
    if (producer == 0) {
        assert(signal(SIGPIPE, SIG_DFL) != SIG_ERR);
        sigset_t pipe_signal, current, pending;
        sigemptyset(&pipe_signal);
        sigaddset(&pipe_signal, SIGPIPE);
        bool queue_pipe = source != PIPE_NONE;
        assert(sigprocmask(queue_pipe ? SIG_BLOCK : SIG_UNBLOCK, &pipe_signal, NULL) == 0);
        if (source == PIPE_PROCESS) assert(kill(getpid(), SIGPIPE) == 0);
        if (source == PIPE_THREAD) assert(pthread_kill(pthread_self(), SIGPIPE) == 0);
        check_bridge_loss(surface, dir, path, true);
        assert(sigprocmask(SIG_SETMASK, NULL, &current) == 0);
        assert(sigismember(&current, SIGPIPE) == queue_pipe);
        assert(sigpending(&pending) == 0 && sigismember(&pending, SIGPIPE) == queue_pipe);
        if (queue_pipe) {
            int received;
            assert(sigwait(&pipe_signal, &received) == 0 && received == SIGPIPE);
            assert(sigpending(&pending) == 0 && sigismember(&pending, SIGPIPE) == 0);
        }
        _exit(0);
    }
    reap(producer);
}

static void rebuild_surface(struct surface *surface)
{
    assert(inix_metal_write_begin(&surface->completion));
    write_rows(surface, 0, 16, 4);
    inix_metal_write_rebuilt(&surface->completion);
    inix_metal_write_end(&surface->completion, true);
}

static void check_reservation_order(struct surface *surfaces)
{
    struct inix_surface_target forward[] = {
        { 1, &surfaces[0] }, { 2, &surfaces[1] },
    };
    struct inix_surface_target reverse[] = {
        { 2, &surfaces[1] }, { 1, &surfaces[0] }, { 2, &surfaces[1] },
    };
    assert(inix_order_metal_targets(forward, 2) == 2);
    assert(inix_order_metal_targets(reverse, 3) == 2);
    inix_surface_lock_word *first = &((struct surface *)forward[0].surface)->completion;
    inix_surface_lock_word *second = &((struct surface *)forward[1].surface)->completion;
    assert(inix_metal_write_begin(first));

    int waiting[2], proceed[2];
    assert(pipe(waiting) == 0 && pipe(proceed) == 0);
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        close(waiting[0]);
        close(proceed[1]);
        advance_fd = waiting[1];
        ready_fd = proceed[0];
        advances = 1;
        for (size_t i = 0; i < 2; i++)
            assert(inix_metal_write_begin(&((struct surface *)reverse[i].surface)->completion));
        for (size_t i = 0; i < 2; i++)
            inix_metal_write_end(&((struct surface *)reverse[i].surface)->completion, true);
        _exit(0);
    }
    close(waiting[1]);
    close(proceed[0]);
    wait_for_peer(waiting[0]);
    assert(inix_metal_write_begin(second));
    inix_metal_write_end(second, true);
    inix_metal_write_end(first, true);
    signal_peer(proceed[1]);
    reap(child);
    close(waiting[0]);
    close(proceed[1]);
    assert(inix_metal_completion(first) == INIX_SURFACE_LOCKED);
    assert(inix_metal_completion(second) == INIX_SURFACE_LOCKED);
}

// Publish the BGRA readback with row padding. Keep the writer alive for simctl.
static int publish_readback(size_t width, size_t height)
{
    assert(width && width < 64 && height && height <= 64);
    struct surface surface = { .width = width, .height = height, .stride = (width + 1) * 4 };
    assert(inix_metal_write_begin(&surface.completion));
    assert(inix_surface_lock(&surface.pixels_lock, false, false, surface.pixels,
                             IOSurfaceGetAllocSize(&surface)) == INIX_SURFACE_LOCKED);
    memset(surface.pixels, 0xa5, IOSurfaceGetAllocSize(&surface));
    for (size_t y = 0; y < height; y++)
        assert(fread(surface.pixels + y * surface.stride, width * 4, 1, stdin) == 1);
    inix_surface_unlock(&surface.pixels_lock);
    inix_metal_write_end(&surface.completion, true);
    assert(capture(&surface, 0) == INIX_SURFACE_LOCKED);
    assert(putchar('1') == '1' && fflush(stdout) == 0);
    assert(getchar() == EOF);
    return 0;
}

enum { CADENCE_THREADS = 8, CADENCE_BEGINS = 2000 };

struct cadence_writer {
    int gate;
    uint64_t duration;
};

static void *write_cadence(void *arg)
{
    const struct cadence_writer *writer = arg;
    struct swch chain = {0};
    wait_for_peer(writer->gate);
    for (int i = 0; i < CADENCE_BEGINS; i++) {
        assert(SFBSwapchainSwapBegin(&chain, writer->duration, NULL) == 1);
        assert(chain.render_start_ns && sw_cadence);
        sb_cadence_add(sw_cadence, SB_RENDER, sw_cadence->start_ns, writer->duration);
    }
    return NULL;
}

static void check_parallel_cadence(uint64_t origin)
{
    pthread_t threads[CADENCE_THREADS];
    struct cadence_writer writers[CADENCE_THREADS];
    int gate[2];
    assert(pipe(gate) == 0);
    for (unsigned i = 0; i < CADENCE_THREADS; i++) {
        writers[i] = (struct cadence_writer){ .gate = gate[0], .duration = i + 1 };
        assert(pthread_create(&threads[i], NULL, write_cadence, &writers[i]) == 0);
    }
    for (int i = 0; i < CADENCE_THREADS; i++) signal_peer(gate[1]);
    for (int i = 0; i < CADENCE_THREADS; i++) assert(pthread_join(threads[i], NULL) == 0);
    close(gate[0]);
    close(gate[1]);

    assert(sw_cadence->start_ns == origin);
    uint64_t begins = 0;
    for (int i = 0; i < SB_WINDOWS; i++) begins += sw_cadence->window[i][SB_BEGIN].count;
    assert(begins == CADENCE_THREADS * CADENCE_BEGINS);
    assert(atomic_load_explicit(&sw_begins, memory_order_relaxed) == begins);
    struct sb_stat render = sw_cadence->window[0][SB_RENDER];
    assert(render.count == begins);
    assert(render.total_ns == begins * (CADENCE_THREADS + 1) / 2);
    assert(render.max_ns == CADENCE_THREADS);
}

static void check_cadence(const char *dir, uint64_t origin)
{
    struct sb_cadence boundary = { .start_ns = 100 };
    sb_cadence_add(&boundary, SB_WAKE, 99, 10);
    sb_cadence_add(&boundary, SB_WAKE, 100, 20);
    sb_cadence_add(&boundary, SB_WAKE, 100 + SB_WINDOW_NS, 30);
    sb_cadence_add(&boundary, SB_WAKE, 100 + SB_WINDOWS * SB_WINDOW_NS, 40);
    assert(boundary.window[0][SB_WAKE].count == 1 && boundary.window[0][SB_WAKE].max_ns == 20);
    assert(boundary.window[1][SB_WAKE].count == 1 && boundary.window[1][SB_WAKE].max_ns == 30);

    char path[1024];
    assert(snprintf(path, sizeof path, "%s/simfb-%d.bin", dir, getpid()) < (int)sizeof path);
    FILE *input = fopen(path, "rb");
    assert(input && fread(&boundary, sizeof boundary, 1, input) == 1);
    assert(fgetc(input) == EOF && fclose(input) == 0 && boundary.start_ns == origin);
    uint64_t counts[SB_METRICS] = {0};
    for (int i = 0; i < SB_WINDOWS; i++)
        for (int metric = 0; metric < SB_METRICS; metric++)
            counts[metric] += boundary.window[i][metric].count;
    assert(counts[SB_STAGE_FAIL] && counts[SB_STAGE_FAIL] < counts[SB_STAGE]);
    assert(counts[SB_PUBLISH_FAIL] && counts[SB_PUBLISH_FAIL] < counts[SB_PUBLISH]);
    assert(counts[SB_PUBLISH_QUEUE] == counts[SB_PUBLISH]);
}

int main(int argc, char **argv)
{
    assert(argc == 2 || (argc == 6 && !strcmp(argv[4], "--")));
    alarm(10);
    assert(setenv("INIX_SFB_FRAME_DIR", argv[1], 1) == 0);
    if (argc == 6) return publish_readback(strtoul(argv[2], NULL, 10), strtoul(argv[3], NULL, 10));
    assert(setenv("INIX_SFB_KEEP", "2", 1) == 0);
    uint64_t origin = sw_clock_ns();
    char timestamp[32];
    snprintf(timestamp, sizeof timestamp, "%llu", (unsigned long long)origin);
    assert(setenv("INIX_SB_CADENCE_DIR", argv[1], 1) == 0);
    assert(setenv("INIX_SB_CADENCE_START", timestamp, 1) == 0);
    check_parallel_cadence(origin);
    char path[1024];
    assert(snprintf(path, sizeof path, "%s/sfbframe-%d-last.raw", argv[1], getpid()) < (int)sizeof path);

    const size_t size = 2 * sizeof(struct surface);
    struct surface *surface = mmap(NULL, size, PROT_READ | PROT_WRITE,
                                   MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    assert(surface != MAP_FAILED);
    for (size_t i = 0; i < 2; i++) {
        surface[i].width = 2;
        surface[i].height = 2;
        surface[i].stride = 8;
        atomic_init(&surface[i].pixels_lock, 0);
        atomic_init(&surface[i].completion, 0);
    }
    check_reservation_order(surface);

    write_rows(surface, 0, 16, 1);
    assert(capture(surface, 0) == INIX_SURFACE_LOCKED);
    check_frame(path, 1);
    check_surface_reuse(surface, path);
    check_pending_writes(surface, path);
    check_abandoned_write(surface, path);

    assert(inix_metal_write_begin(&surface->completion));
    write_rows(surface, 8, 8, 4);
    inix_metal_write_end(&surface->completion, true);
    assert(capture(surface, 0) == INIX_SURFACE_INCOMPLETE);
    check_frame(path, 2);

    assert(inix_metal_write_begin(&surface->completion));
    assert(inix_metal_write_begin(&surface->completion));
    inix_metal_write_end(&surface->completion, false);
    write_rows(surface, 0, 16, 4);
    inix_metal_write_rebuilt(&surface->completion);
    inix_metal_write_end(&surface->completion, true);
    assert(capture(surface, 0) == INIX_SURFACE_INCOMPLETE);
    check_frame(path, 2);

    rebuild_surface(surface);
    assert(capture(surface, 0) == INIX_SURFACE_LOCKED);
    check_frame(path, 4);

    check_broken_fifo(surface, argv[1], path, PIPE_NONE);
    rebuild_surface(surface);
    check_broken_fifo(surface, argv[1], path, PIPE_PROCESS);
    rebuild_surface(surface);
    check_broken_fifo(surface, argv[1], path, PIPE_THREAD);
    rebuild_surface(surface);
    check_bridge_loss(surface, argv[1], path, false);
    rebuild_surface(surface);
    check_publication_retry(surface, argv[1]);
    check_frame_pool(argv[1]);
    check_numbered_frames(surface, argv[1], path);
    check_shutdown_drain(surface, argv[1]);
    check_cadence(argv[1], origin);
    assert(munmap(surface, size) == 0);
    puts("simfb swap capture, publication retry, shutdown drain, Metal recovery, bridge loss and reservation order: ok");
    return 0;
}
