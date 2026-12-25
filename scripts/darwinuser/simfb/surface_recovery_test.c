#define _DEFAULT_SOURCE
#include "../iosurf/surface_lock.h"
#include "frame.h"

#include <assert.h>
#include <sys/mman.h>
#include <sys/wait.h>

struct surface {
    inix_surface_lock_word lock;
    uint8_t pixels[16];
};

static bool capture(struct surface *surface, const char *path)
{
    if (inix_surface_lock(&surface->lock, true, true, NULL, 0) != INIX_SURFACE_LOCKED)
        return false;
    bool saved = sfb_write_frame(path, 2, 2, 8, 0x42475241, surface->pixels, sizeof surface->pixels, 0);
    inix_surface_unlock(&surface->lock);
    return saved;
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
    for (size_t i = 0; i < sizeof pixels; i++)
        assert(pixels[i] == expected);
}

static void reap_writer(pid_t child)
{
    int status;
    assert(waitpid(child, &status, 0) == child);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
}

static void check_recovery(const char *path, bool unreaped)
{
    struct surface *surface = mmap(NULL, sizeof *surface, PROT_READ | PROT_WRITE,
                                   MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    assert(surface != MAP_FAILED);
    atomic_init(&surface->lock, 0);
    memset(surface->pixels, 1, sizeof surface->pixels);
    assert(capture(surface, path));
    check_frame(path, 1);

    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        assert(inix_surface_lock(&surface->lock, false, false, surface->pixels,
                                 sizeof surface->pixels) == INIX_SURFACE_LOCKED);
        memset(surface->pixels, 2, sizeof surface->pixels / 2);
        assert(raise(SIGSTOP) == 0);
        _exit(0);
    }
    siginfo_t info = {0};
    assert(waitid(P_PID, child, &info, WSTOPPED) == 0);
    assert(info.si_pid == child && info.si_code == CLD_STOPPED);
#ifdef __linux__
    bool dead;
    uint64_t generation = inix_surface_process_generation(child, &dead);
    assert(generation && !dead);
    assert(generation == atomic_load(&surface->lock) >> INIX_SURFACE_GENERATION_SHIFT);
#endif
    assert(inix_surface_lock(&surface->lock, false, true, surface->pixels,
                             sizeof surface->pixels) == INIX_SURFACE_BUSY);
    assert(!capture(surface, path));
    check_frame(path, 1);
    assert(kill(child, SIGCONT) == 0);

    assert(waitid(P_PID, child, &info, WEXITED | WNOWAIT) == 0);
    assert(info.si_pid == child && info.si_code == CLD_EXITED && info.si_status == 0);
    if (!unreaped) reap_writer(child);
    assert(surface->pixels[0] == 2 && surface->pixels[8] == 1);
    assert(inix_surface_lock(&surface->lock, true, true, NULL, 0) == INIX_SURFACE_INCOMPLETE);
    assert(!capture(surface, path));
    check_frame(path, 1);

    assert(inix_surface_lock(&surface->lock, false, false, surface->pixels,
                             sizeof surface->pixels) == INIX_SURFACE_LOCKED);
    for (size_t i = 0; i < sizeof surface->pixels; i++)
        assert(surface->pixels[i] == 0);
    memset(surface->pixels, 3, sizeof surface->pixels);
    inix_surface_unlock(&surface->lock);
    assert(capture(surface, path));
    check_frame(path, 3);

    if (unreaped) reap_writer(child);
    assert(munmap(surface, sizeof *surface) == 0);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    check_recovery(argv[1], true);
    check_recovery(argv[1], false);
    puts("simfb dead and unreaped writer recovery self-test: ok");
    return 0;
}
