#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    char *p = malloc(8);
    p[8 + argc] = 1; /* heap-buffer-overflow, always reported */
    printf("%d\n", p[0]);
    free(p);
    return 0;
}
