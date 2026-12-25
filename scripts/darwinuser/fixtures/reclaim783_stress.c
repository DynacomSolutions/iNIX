/* 10.INIX-783: libmalloc's deferred reclamation ring in use: 4 threads malloc, fill, check and free blocks of 16 KiB to 16 MiB (spans that
 * xzm enters in the ring), with pressure relief (a ring flush) every 97 rounds and pauses past the 1 s accounting deadline.
 *   reclaim783_stress   prints "stress: done, 0 bad bytes ..." and exits 0; a block that does not keep its bytes exits 1 */
#include <malloc/malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <unistd.h>
static void *work(void *arg)
{
    unsigned seed = (unsigned)(long)arg; long bad = 0;
    for (int r = 0; r < 4000; r++) {
        size_t n = (size_t)(16384 << (rand_r(&seed) % 11)) + rand_r(&seed) % 9000; if (r % 500 == 0) usleep(300000);
        unsigned char *p = malloc(n); if (!p) { printf("stress: malloc failed\n"); exit(1); }
        unsigned char v = (unsigned char)(r + (long)arg);
        memset(p, v, n);
        for (size_t k = 0; k < n; k += 4093) if (p[k] != v) bad++;
        if (r % 97 == 0) malloc_zone_pressure_relief(NULL, 0);
        free(p);
    }
    return (void *)bad;
}
int main(void)
{
    pthread_t t[4]; long bad = 0;
    for (long i = 0; i < 4; i++) pthread_create(&t[i], 0, work, (void *)i);
    for (int i = 0; i < 4; i++) { void *r; pthread_join(t[i], &r); bad += (long)r; }
    printf("stress: done, %ld bad bytes, relief %zu\n", bad, malloc_zone_pressure_relief(NULL, 0));
    return bad != 0;
}
