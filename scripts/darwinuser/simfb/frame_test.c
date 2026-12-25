#define _POSIX_C_SOURCE 200809L
#include "frame.h"

#include <assert.h>
#include <signal.h>
#include <string.h>
#include <sys/resource.h>

int main(int argc, char **argv)
{
    assert(argc == 2);
    const char *path = argv[1];
    const uint8_t pixels[2][12] = {
        {1, 2, 3, 255, 4, 5, 6, 255, 255, 255, 255, 255},
        {7, 8, 9, 255, 10, 11, 12, 255, 255, 255, 255, 255},
    };
    const uint8_t expected[] = {
        'S', 'F', 'B', 'F', 2, 0, 0, 0, 2, 0, 0, 0, 12, 0, 0, 0, 'A', 'R', 'G', 'B',
        1, 2, 3, 255, 4, 5, 6, 255, 255, 255, 255, 255,
        7, 8, 9, 255, 10, 11, 12, 255, 255, 255, 255, 255,
        123, 0, 0, 0, 0, 0, 0, 0,
    };
    assert(sfb_write_frame(path, 2, 2, 12, 0x42475241, pixels, sizeof pixels, 123));
    assert(!sfb_write_frame(path, 2, 2, 4, 0x42475241, pixels, sizeof pixels, 0));
    assert(!sfb_write_frame(path, 2, 2, 12, 0x42475241, pixels, sizeof pixels - 1, 0));

    // Refuse to publish a frame when the system stops a write after the header.
    assert(signal(SIGXFSZ, SIG_IGN) != SIG_ERR);
    const struct rlimit limit = {22, 22};
    assert(setrlimit(RLIMIT_FSIZE, &limit) == 0);
    assert(!sfb_write_frame(path, 2, 2, 12, 0x42475241, pixels, sizeof pixels, 0));

    uint8_t bytes[sizeof expected];
    FILE *file = fopen(path, "rb");
    assert(file);
    assert(fread(bytes, sizeof bytes, 1, file) == 1);
    assert(fgetc(file) == EOF);
    assert(fclose(file) == 0);
    assert(memcmp(bytes, expected, sizeof bytes) == 0);
    puts("simfb frame self-test: ok");
    return 0;
}
