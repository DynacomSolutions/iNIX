#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    char *p = malloc(8);
    p[argc] = 0;
    printf("%d\n", p[0]);
    free(p);
    return 0;
}
