#ifndef INIX_SWAP_CAPTURE_H
#define INIX_SWAP_CAPTURE_H

#include <pthread.h>
#include <stdatomic.h>
#include <sys/mman.h>
#include "cadence.h"

static bool sw_path(char *path, size_t size, const char *dir, const char *tag) {
    int len = snprintf(path, size, "%s/sfbframe-%d-%s.raw", dir, getpid(), tag);
    return len > 0 && (size_t)len < size;
}

struct sw_frame {
    size_t width, height, stride, bytes, capacity;
    uint32_t format, surface_id;
    unsigned long number;
    uint64_t stamp, lock_ns, stage_ns;
    bool trace;
    char dir[1024];
    uint8_t *pixels;
};

// Reusable bounded frame pool: avoids per-frame ~12.65 MB malloc/mmap,
// page faults, and free/munmap on steady-state captures.
// 3 slots: up to 2 queued captures (matching sw_capture_slots) plus 1 failed
// snapshot held by sw_process_capture while a newer capture is staged.
enum { SW_FRAME_POOL_SLOTS = 3 };
static pthread_mutex_t sw_frame_pool_lock = PTHREAD_MUTEX_INITIALIZER;
static struct sw_frame sw_frame_pool[SW_FRAME_POOL_SLOTS];
static bool sw_frame_pool_in_use[SW_FRAME_POOL_SLOTS];

static struct sw_frame *sw_frame_acquire(size_t bytes) {
    struct sw_frame *slot = NULL;
    pthread_mutex_lock(&sw_frame_pool_lock);
    // Prefer an idle slot that already has enough capacity to avoid realloc.
    for (int i = 0; i < SW_FRAME_POOL_SLOTS; i++) {
        if (!sw_frame_pool_in_use[i] && sw_frame_pool[i].capacity >= bytes) {
            sw_frame_pool_in_use[i] = true;
            slot = &sw_frame_pool[i];
            break;
        }
    }
    if (!slot) {
        for (int i = 0; i < SW_FRAME_POOL_SLOTS; i++) {
            if (!sw_frame_pool_in_use[i]) {
                sw_frame_pool_in_use[i] = true;
                slot = &sw_frame_pool[i];
                break;
            }
        }
    }
    pthread_mutex_unlock(&sw_frame_pool_lock);
    if (!slot) {
        slot = calloc(1, sizeof *slot);
        if (!slot) return NULL;
    }
    if (slot->capacity < bytes) {
        // Free before malloc rather than realloc so growth does not copy stale pixels.
        free(slot->pixels);
        slot->pixels = malloc(bytes);
        if (!slot->pixels) {
            slot->capacity = 0;
            if (slot >= sw_frame_pool && slot < sw_frame_pool + SW_FRAME_POOL_SLOTS) {
                pthread_mutex_lock(&sw_frame_pool_lock);
                sw_frame_pool_in_use[slot - sw_frame_pool] = false;
                pthread_mutex_unlock(&sw_frame_pool_lock);
            } else {
                free(slot);
            }
            return NULL;
        }
        slot->capacity = bytes;
    }
    return slot;
}

static void sw_frame_release(struct sw_frame *frame) {
    if (!frame) return;
    if (frame >= sw_frame_pool && frame < sw_frame_pool + SW_FRAME_POOL_SLOTS) {
        pthread_mutex_lock(&sw_frame_pool_lock);
        sw_frame_pool_in_use[frame - sw_frame_pool] = false;
        pthread_mutex_unlock(&sw_frame_pool_lock);
        return;
    }
    free(frame->pixels);
    free(frame);
}

static bool sw_save(const char *path, const struct sw_frame *frame, const char *tag,
                    uint64_t stamp, const char *published) {
    // The last frame is complete and immutable. Its next publication replaces the inode.
    // Use the normal write path if the destination exists or the filesystem refuses links.
    bool saved = (published && link(published, path) == 0) ||
        sfb_write_frame(path, frame->width, frame->height, frame->stride, frame->format,
                        frame->pixels, frame->bytes, stamp);
    if (saved && sw_logn(frame->number))
        sfb_log("frame %lu (surface id %u) written to %s\n", frame->number, frame->surface_id, path);
    if (!saved)
        sfb_log("frame %lu: could not save %s (%zux%zu, stride %zu)\n",
                frame->number, tag, frame->width, frame->height, frame->stride);
    return saved;
}

static uint64_t sw_clock_ns(void) {
    struct timespec ts;
    return clock_gettime(CLOCK_MONOTONIC, &ts) == 0 ? (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec : 0;
}

static struct sb_cadence *sw_cadence;
static bool sw_trace_capture;

static void sw_init_capture_options(void) {
    sw_trace_capture = getenv("INIX_SFB_TRACE_CAPTURE") != NULL;
    const char *dir = getenv("INIX_SB_CADENCE_DIR"), *start = getenv("INIX_SB_CADENCE_START");
    if (!dir || !*dir || !start) return;
    uint64_t origin = strtoull(start, NULL, 10);
    if (!origin) return;
    char path[1024];
    int n = snprintf(path, sizeof path, "%s/simfb-%d.bin", dir, getpid());
    if (n <= 0 || (size_t)n >= sizeof path) return;
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return;
    if (ftruncate(fd, sizeof *sw_cadence) == 0) {
        void *map = mmap(NULL, sizeof *sw_cadence, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (map != MAP_FAILED) {
            sw_cadence = map;
            sw_cadence->start_ns = origin;
        }
    }
    close(fd);
}

static void sw_cadence_span(enum sb_metric metric, uint64_t bucket, uint64_t from, uint64_t to) {
    if (bucket && from && to >= from) sb_cadence_add(sw_cadence, metric, bucket, to - from);
}

static bool sw_publish_frame(const struct sw_frame *frame, uint64_t bucket, uint64_t queued) {
    const char *dir = frame->dir;
    uint64_t start = frame->trace || bucket ? sw_clock_ns() : 0;
    if (bucket) sw_cadence_span(SB_PUBLISH_QUEUE, bucket, queued, start);
    unsigned long n = frame->number;
    char last_path[1024];
    bool saved = sw_path(last_path, sizeof last_path, dir, "last") &&
        sw_save(last_path, frame, "last", frame->stamp, NULL);
    if (saved) {
        char sample_path[1024] = {0};
        if (n == 1 || n == 10 || n == 60 || n == 200) {
            char tag[24];
            snprintf(tag, sizeof tag, "%lu", n);
            if (sw_path(sample_path, sizeof sample_path, dir, tag) &&
                !sw_save(sample_path, frame, tag, 0, frame->stamp ? NULL : last_path))
                sample_path[0] = 0;
        }
        // The ring lets a reader find the first published frame after a request.
        static long keep = -1;
        static unsigned long ring[64];
        static unsigned ri;
        if (keep < 0) {
            const char *value = getenv("INIX_SFB_KEEP");
            keep = value ? atol(value) : 0;
            if (keep > 64) keep = 64;
        }
        if (keep > 0) {
            char tag[32], seq_path[1024];
            snprintf(tag, sizeof tag, "seq-%010lu", n);
            const char *reuse = !frame->stamp ? last_path : (sample_path[0] ? sample_path : NULL);
            if (sw_path(seq_path, sizeof seq_path, dir, tag) &&
                sw_save(seq_path, frame, tag, 0, reuse)) {
                if (ring[ri]) {
                    char old[32], path[1024];
                    snprintf(old, sizeof old, "seq-%010lu", ring[ri]);
                    if (sw_path(path, sizeof path, dir, old)) unlink(path);
                }
                ring[ri] = n;
                ri = (ri + 1) % keep;
            }
        }
    }
    if (frame->trace || bucket) {
        uint64_t end = sw_clock_ns();
        if (start) sw_cadence_span(SB_PUBLISH, bucket, start, end);
        if (!saved) sb_cadence_add(sw_cadence, SB_PUBLISH_FAIL, bucket, 0);
        if (frame->trace && start && end >= start)
            sfb_log("capture submit %lu lock %.3f ms publish %.3f ms lock result 0 saved %d stage %.3f ms\n",
                    n, frame->lock_ns / 1e6, (end - start) / 1e6, saved, frame->stage_ns / 1e6);
    }
    return saved;
}

static atomic_ulong sw_published;

// The serial writer keeps the newest failed snapshot until it succeeds or a
// newer capture supersedes it. Retrying never reads the IOSurface again.
static void sw_process_capture(struct sw_frame *frame, unsigned long number, uint64_t bucket, uint64_t queued) {
    static struct sw_frame *failed;
    static unsigned long newest;
    if (frame) {
        if (number < newest) {
            sw_frame_release(frame);
            return;
        }
        newest = number;
        sw_frame_release(failed);
        failed = frame;
    }
    if (failed && failed->number == number && sw_publish_frame(failed, bucket, queued)) {
        atomic_store_explicit(&sw_published, number, memory_order_relaxed);
        sw_frame_release(failed);
        failed = NULL;
    }
}

static struct sw_frame *sw_copy_frame(const char *dir, const struct swch *chain) {
    IOSurfaceRef surface = chain->front;
    size_t width = IOSurfaceGetWidth(surface), height = IOSurfaceGetHeight(surface);
    size_t stride = IOSurfaceGetBytesPerRow(surface), available = IOSurfaceGetAllocSize(surface);
    const void *pixels = IOSurfaceGetBaseAddress(surface);
    if (!pixels || width != chain->w || height != chain->h2 ||
        !width || !height || height > UINT32_MAX || stride > UINT32_MAX ||
        width > stride / 4 || height > available / stride ||
        height > (SIZE_MAX - sizeof(struct sw_frame)) / stride)
        return NULL;

    const size_t bytes = height * stride, dir_length = strlen(dir);
    if (dir_length >= sizeof(((struct sw_frame *)0)->dir)) return NULL;
    struct sw_frame *frame = sw_frame_acquire(bytes);
    if (!frame) return NULL;
    uint8_t *dst_pixels = frame->pixels;
    size_t capacity = frame->capacity;
    *frame = (struct sw_frame){
        .width = width, .height = height, .stride = stride, .bytes = bytes, .capacity = capacity,
        .format = IOSurfaceGetPixelFormat(surface), .surface_id = IOSurfaceGetID(surface),
        .number = chain->submitted, .stamp = chain->submit_ns,
        .pixels = dst_pixels,
    };
    memcpy(frame->dir, dir, dir_length + 1);
    memcpy(frame->pixels, pixels, bytes);
    return frame;
}

static void sw_reserve_capture(void);
static void sw_release_capture(void);
static void sw_queue_capture(struct sw_frame *frame, unsigned long number, uint64_t bucket, uint64_t queued);

static void sw_stage_capture(struct swch *chain, const char *dir, unsigned long n, uint64_t bucket) {
    bool trace_capture = sw_trace_capture;
    uint64_t start = trace_capture || bucket ? sw_clock_ns() : 0;
    sw_reserve_capture();
    uint64_t reserved = start ? sw_clock_ns() : 0;
    int result = sw_lock_for_capture(chain->front);
    uint64_t locked = start ? sw_clock_ns() : 0;
    struct sw_frame *frame = NULL;
    if (result == KERN_SUCCESS) {
        frame = sw_copy_frame(dir, chain);
        IOSurfaceUnlock(chain->front, kIOSurfaceLockReadOnly | kIOSurfaceLockAvoidSync, NULL);
    }
    uint64_t end = start ? sw_clock_ns() : 0;
    if (start) {
        sw_cadence_span(SB_RESERVE, bucket, start, reserved);
        sw_cadence_span(SB_LOCK, bucket, reserved, locked);
        sw_cadence_span(SB_STAGE, bucket, start, end);
        if (!frame) sb_cadence_add(sw_cadence, SB_STAGE_FAIL, bucket, 0);
    }
    if (frame) {
        frame->trace = trace_capture && start && reserved >= start && locked >= reserved && end >= locked;
        if (frame->trace) {
            frame->lock_ns = locked - reserved;
            frame->stage_ns = end - start;
        }
        chain->staged = n;
        sw_queue_capture(frame, n, end ? bucket : 0, end);
    } else {
        sw_release_capture();
        if (trace_capture && reserved && locked >= reserved)
            sfb_log("capture submit %lu lock %.3f ms publish 0.000 ms lock result %d saved 0\n",
                    n, (locked - reserved) / 1e6, result);
    }
}

static _Atomic uint64_t sw_tbegin;
static atomic_ulong sw_begins;

unsigned long SFBSwapchainSwapBegin(void *sc, unsigned long t, void *p) {
    static pthread_once_t capture_once = PTHREAD_ONCE_INIT;
    static atomic_bool cadence_finished;
    struct swch *chain = sc;
    unsigned long n = chain->submitted;
    atomic_store_explicit(&sw_tbegin, t, memory_order_relaxed);
    pthread_once(&capture_once, sw_init_capture_options);
    uint64_t at = sw_cadence && !atomic_load_explicit(&cadence_finished, memory_order_relaxed) ? sw_clock_ns() : 0;
    if (at && !sb_cadence_active(sw_cadence->start_ns, at)) {
        if (at >= sw_cadence->start_ns)
            atomic_store_explicit(&cadence_finished, true, memory_order_relaxed);
        at = 0;
    }
    if (at) sb_cadence_add(sw_cadence, SB_BEGIN, at, 0);
    const char *dir = getenv("INIX_SFB_FRAME_DIR");
    // Wait for queued Metal writes. Copy before the swapchain can reuse the surface.
    if (chain == sw_live && chain->front && n && dir && *dir) {
        if (chain->staged == n) {
            if (atomic_load_explicit(&sw_published, memory_order_relaxed) < n) {
                sw_reserve_capture();
                uint64_t queued = at ? sw_clock_ns() : 0;
                sw_cadence_span(SB_RESERVE, at, at, queued);
                sw_queue_capture(NULL, n, queued ? at : 0, queued);
            }
        } else {
            sw_stage_capture(chain, dir, n, at);
        }
    }
    if (chain->pending) {
        CFRelease(chain->pending);
        chain->pending = NULL;
    }
    unsigned long begin = atomic_fetch_add_explicit(&sw_begins, 1, memory_order_relaxed) + 1;
    if (sw_logn(begin)) TRACE("SFBSwapchainSwapBegin #%lu (%p, 0x%lx, %p) -> 1", begin, sc, t, p);
    chain->render_start_ns = at ? sw_clock_ns() : 0;
    return 1;
}

#endif
