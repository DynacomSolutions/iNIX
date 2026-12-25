#import <Foundation/Foundation.h>
#import <objc/runtime.h>

// 4.INIX-391: which strings become tagged pointer strings? Without arguments: for every character code and every length from 1 to 12, is "ccc...c" tagged?
// With a file argument: one line per string, `TAGW <0 or 1> <string>` (the file is read as Latin-1, one string per line).
static int tagged(NSString *s) { return strcmp(class_getName(object_getClass(s)), "NSTaggedPointerString") == 0; }
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc > 1) {
            char line[4096]; FILE *f = fopen(argv[1], "r");
            while (fgets(line, sizeof line, f)) {
                size_t n = strlen(line); while (n && line[n - 1] == '\n') line[--n] = 0;
                NSString *s = [[NSString alloc] initWithBytes:line length:n encoding:NSISOLatin1StringEncoding];
                printf("TAGW\t%d\t%s\n", tagged(s), line);
            }
            return 0;
        }
        for (int c = 1; c < 256; c++) {
            char flags[13] = {0};
            for (int len = 1; len <= 12; len++) {
                char buf[16]; memset(buf, c, len); buf[len] = 0;
                NSString *s = [[NSString alloc] initWithBytes:buf length:len encoding:NSISOLatin1StringEncoding];
                flags[len - 1] = tagged(s) ? 'T' : '.';
            }
            printf("TAGCH\t%d\t%s\n", c, flags);
        }
    }
    return 0;
}
