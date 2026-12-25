#import <Foundation/Foundation.h>

// 4.INIX-391: prints -[NSString hash] of the lines on stdin, to check coredata.cf_string_hash for strings of more than 96 characters.
int main(void) {
    @autoreleasepool {
        char l[4096];
        while (fgets(l, sizeof l, stdin)) {
            l[strcspn(l, "\n")] = 0;
            NSString *s = [NSString stringWithUTF8String:l];
            printf("HASH\t%lu\t%lu\t%s\n", (unsigned long)s.length, (unsigned long)s.hash, l);
        }
    }
    return 0;
}
