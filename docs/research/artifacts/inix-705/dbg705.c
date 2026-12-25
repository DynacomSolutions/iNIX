#include <stdio.h>

static int square(int v)
{
    return v * v;
}

int main(int argc, char **argv)
{
    int value = 41;
    value = value + argc;
    int sq = square(value);
    printf("value=%d sq=%d\n", value, sq);
    return sq == 1764 ? 0 : 3;
}
