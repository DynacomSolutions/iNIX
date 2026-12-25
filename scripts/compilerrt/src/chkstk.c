/* INIX-152: a 200 kB stack frame. Does clang emit ___chkstk_darwin for it on Apple targets? */
#include <string.h>
__attribute__((noinline)) int big(int n) { volatile char buf[200000]; memset((void *)buf, n, sizeof buf); return buf[n]; }
int main(int argc, char **argv) { (void)argv; return big(argc); }
