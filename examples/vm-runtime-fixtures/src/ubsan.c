#include <limits.h>
#include <stdio.h>

int main(int argc, char **argv) {
    int x = INT_MAX - 1 + argc;
    x += argc; /* signed integer overflow, reported and execution continues */
    printf("%d\n", x);
    return 0;
}
