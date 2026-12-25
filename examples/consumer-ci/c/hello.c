#include <stdio.h>
#include <CoreFoundation/CoreFoundation.h>

int main(void) {
    CFStringRef s = CFSTR("consumer-ci");
    printf("%ld\n", (long)CFStringGetLength(s));
    return 0;
}
