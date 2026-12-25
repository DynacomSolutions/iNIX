// 10.INIX-662: write and read the XCTestConfiguration that a hosted XCTest bundle reads from XCTestConfigurationFilePath, by the Objective-C
// runtime only (NSClassFromString, class_copyPropertyList, key-value coding, NSKeyedArchiver). No XCTest header or stub is needed; XCTest is
// dlopen'd by leaf name, so DYLD_FRAMEWORK_PATH chooses it. The same binary runs in an iOS simulator on the Mac and under dxrun on Linux.
//   xcconfig props                                                   list the class's declared properties and their type encodings
//   xcconfig make OUT BUNDLE [MODULE] [--ui] [--target-id ID] [--target-path PATH] [--test-timeout SECONDS]
//                                                                    archive a configuration for BUNDLE (no IDE reporting; --ui enables UI testing, 14.INIX-813; --test-timeout sets testTimeoutsEnabled + defaultTestExecutionTimeAllowance)
//   xcconfig dump FILE                                               unarchive FILE and print every declared property's value
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <dlfcn.h>

static Class cfgClass(void) {
    if (!dlopen("XCTest.framework/XCTest", RTLD_NOW)) { fprintf(stderr, "xcconfig: dlopen XCTest: %s\n", dlerror()); exit(2); }
    Class c = NSClassFromString(@"XCTestConfiguration");
    if (!c) { fprintf(stderr, "xcconfig: no XCTestConfiguration class\n"); exit(2); }
    return c;
}

static NSArray<NSString *> *props(Class c, BOOL attrs) {
    NSMutableArray *out = [NSMutableArray array];
    unsigned n = 0; objc_property_t *p = class_copyPropertyList(c, &n);
    for (unsigned i = 0; i < n; i++) {
        NSString *name = @(property_getName(p[i]));
        [out addObject:attrs ? [NSString stringWithFormat:@"%@ %s", name, property_getAttributes(p[i])] : name];
    }
    free(p);
    return [out sortedArrayUsingSelector:@selector(compare:)];
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 2) { fprintf(stderr, "usage: xcconfig props | make OUT BUNDLE [MODULE] | dump FILE\n"); return 2; }
        Class c = cfgClass(); NSString *mode = @(argv[1]);
        if ([mode isEqual:@"props"]) {
            for (NSString *s in props(c, YES)) printf("%s\n", s.UTF8String);
            return 0;
        }
        if ([mode isEqual:@"make"] && argc >= 4) {
            id cfg = [c new];
            [cfg setValue:[NSURL fileURLWithPath:@(argv[3])] forKey:@"testBundleURL"];
            [cfg setValue:@NO forKey:@"reportResultsToIDE"];
            [cfg setValue:[NSUUID UUID] forKey:@"sessionIdentifier"];
            int i = 4;
            if (i < argc && argv[i][0] != '-') { [cfg setValue:@(argv[i]) forKey:@"productModuleName"]; i++; }
            for (; i < argc; i++) {
                if (!strcmp(argv[i], "--ui")) { [cfg setValue:@YES forKey:@"initializeForUITesting"]; }
                else if (!strcmp(argv[i], "--target-id") && i + 1 < argc) { [cfg setValue:@(argv[++i]) forKey:@"targetApplicationBundleID"]; }
                else if (!strcmp(argv[i], "--target-path") && i + 1 < argc) { [cfg setValue:@(argv[++i]) forKey:@"targetApplicationPath"]; }
                else if (!strcmp(argv[i], "--test-timeout") && i + 1 < argc) {
                    double secs = [@(argv[++i]) doubleValue];
                    if (secs <= 0) { fprintf(stderr, "xcconfig: --test-timeout must be > 0\n"); return 2; }
                    [cfg setValue:@YES forKey:@"testTimeoutsEnabled"];
                    [cfg setValue:@(secs) forKey:@"defaultTestExecutionTimeAllowance"];
                }
                else { fprintf(stderr, "xcconfig: unknown make option: %s\n", argv[i]); return 2; }
            }
            NSError *e = nil;
            NSData *d = [NSKeyedArchiver archivedDataWithRootObject:cfg requiringSecureCoding:NO error:&e];
            if (!d || ![d writeToFile:@(argv[2]) atomically:YES]) { fprintf(stderr, "xcconfig: archive: %s\n", e.description.UTF8String ?: "write failed"); return 1; }
            printf("xcconfig: wrote %s (%lu bytes)\n", argv[2], (unsigned long)d.length);
            return 0;
        }
        if ([mode isEqual:@"dump"] && argc >= 3) {
            NSData *d = [NSData dataWithContentsOfFile:@(argv[2])]; NSError *e = nil;
            NSKeyedUnarchiver *u = [[NSKeyedUnarchiver alloc] initForReadingFromData:d error:&e];
            if (!u) { fprintf(stderr, "xcconfig: %s\n", e.description.UTF8String); return 1; }
            u.requiresSecureCoding = NO;
            id cfg = [u decodeObjectForKey:NSKeyedArchiveRootObjectKey];
            if (![cfg isKindOfClass:c]) { fprintf(stderr, "xcconfig: root is %s\n", object_getClassName(cfg)); return 1; }
            for (NSString *k in props(c, NO)) {
                id v = nil;
                @try { v = [cfg valueForKey:k]; } @catch (NSException *x) { v = [NSString stringWithFormat:@"<%@>", x.name]; }
                printf("%s = %s\n", k.UTF8String, [[[v description] stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] ?: "(nil)");
            }
            return 0;
        }
        fprintf(stderr, "xcconfig: bad arguments\n"); return 2;
    }
}
