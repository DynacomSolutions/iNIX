#include <stdio.h>
/* ABI probes: the script passes -DEXPECT_PTR=4|8 and, for arm64e, -DEXPECT_PTRAUTH=1. */
_Static_assert(sizeof(void *) == EXPECT_PTR, "pointer width");
_Static_assert(sizeof(long) == EXPECT_PTR, "long is pointer-sized on Apple ILP32 and LP64 alike");
#ifdef EXPECT_PTRAUTH
_Static_assert(__has_feature(ptrauth_calls), "arm64e must enable pointer authentication");
#endif
int main(void) { puts("hello from C"); return 0; }
