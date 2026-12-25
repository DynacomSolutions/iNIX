#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
#import <objc/runtime.h>

// 4.INIX-391: which names come back as one object from two separate creations (class and pointer equality per creation path)?
// TAG2 <name> then, per path, `<path>=<class initial><S if two creations are the same object>`.
#define CLS(s) (strcmp(class_getName(object_getClass(s)), "NSTaggedPointerString") == 0 ? 'T' : strcmp(class_getName(object_getClass(s)), "__NSCFConstantString") == 0 ? 'C' : strcmp(class_getName(object_getClass(s)), "NSPathStore2") == 0 ? 'P' : 'o')
#define PATH(label, ...) do { NSString *a = (__VA_ARGS__); NSString *b = (__VA_ARGS__); printf(" %s=%c%s", label, CLS(a), a == b ? "S" : "-"); } while (0)
int main(void) {
    @autoreleasepool {
        char line[4096];
        while (fgets(line, sizeof line, stdin)) {
            size_t n = strlen(line); while (n && line[n - 1] == '\n') line[--n] = 0;
            NSString *base = [NSString stringWithUTF8String:line];
            unichar buf[64]; [base getCharacters:buf range:NSMakeRange(0, base.length)];
            NSData *arch = [NSKeyedArchiver archivedDataWithRootObject:base requiringSecureCoding:NO error:nil];
            NSData *pl = [NSPropertyListSerialization dataWithPropertyList:@{@"k": base} format:NSPropertyListBinaryFormat_v1_0 options:0 error:nil];
            NSData *xml = [NSPropertyListSerialization dataWithPropertyList:@{@"k": base} format:NSPropertyListXMLFormat_v1_0 options:0 error:nil];
            printf("TAG2\t%s\t", line);
            PATH("utf8", [NSString stringWithUTF8String:line]);
            PATH("cfutf8", (__bridge_transfer NSString *)CFStringCreateWithCString(NULL, line, kCFStringEncodingUTF8));
            PATH("chars", [NSString stringWithCharacters:buf length:base.length]);
            PATH("fmt", [NSString stringWithFormat:@"%s", line]);
            PATH("copy", [base copy]);
            PATH("mcopy", [[NSMutableString stringWithString:base] copy]);
            PATH("unarch", [NSKeyedUnarchiver unarchivedObjectOfClass:NSString.class fromData:arch error:nil]);
            PATH("plist", [NSPropertyListSerialization propertyListWithData:pl options:0 format:nil error:nil][@"k"]);
            PATH("xml", [NSPropertyListSerialization propertyListWithData:xml options:0 format:nil error:nil][@"k"]);
            PATH("path", [[@"/a/b" stringByAppendingPathComponent:base] lastPathComponent]);
            PATH("pathext", [[[base stringByAppendingPathExtension:@"mom"] lastPathComponent] stringByDeletingPathExtension]);
            PATH("keypath", [base stringByAppendingString:@""]);
            printf("\n");
        }
    }
    return 0;
}
