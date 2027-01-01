#import "ParityRunner.h"

static int PRRunHeadless(NSString *outputDir,
                         NSString * _Nullable targetPath,
                         BOOL quarantineProbe,
                         PRLanguage language) {
    NSArray<PRCheckResult *> *defaults = [PRRunner defaultChecks];
    NSMutableArray<PRCheckResult *> *results = [NSMutableArray arrayWithCapacity:defaults.count];
    NSMutableDictionary *windowInfo = [@{
        @"hasWindow": @NO,
        @"scaleFactor": @1.0,
        @"screenDescription": @"headless",
    } mutableCopy];

    BOOL anyFail = NO;
    for (PRCheckResult *item in defaults) {
        PRCheckResult *r = [PRRunner runCheckWithID:item.checkID
                                         targetPath:targetPath
                                 runQuarantineProbe:quarantineProbe
                                           language:language
                                         windowInfo:windowInfo];
        if ([item.checkID isEqualToString:@"xcode_resource_oracles"] &&
            [r.metadata[@"oracles"] isKindOfClass:[NSArray class]]) {
            windowInfo[@"oracleResults"] = r.metadata[@"oracles"];
        }
        [results addObject:r];
        if (r.status == PRCheckStatusFail) anyFail = YES;
        fprintf(stdout, "[%s] %s: %s\n",
                [[PRLocalizer statusLabel:r.status language:language] UTF8String],
                [r.checkID UTF8String],
                [(r.summaryDetail ?: @"") UTF8String]);
    }

    NSMutableArray<NSString *> *written = [NSMutableArray array];
    NSError *error = nil;
    if (![PRRunner writeReportFromResults:results
                                 language:language
                               targetPath:targetPath
                              toDirectory:outputDir
                             writtenPaths:written
                                    error:&error]) {
        fprintf(stderr, "error: failed to write report: %s\n",
                [(error.localizedDescription ?: @"unknown") UTF8String]);
        return 2;
    }

    for (NSString *path in written) {
        fprintf(stdout, "report: %s\n", [path UTF8String]);
    }
    return anyFail ? 1 : 0;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        BOOL headless = NO;
        BOOL quarantineProbe = YES;
        NSString *outputDir = nil;
        NSString *targetPath = nil;
        PRLanguage language = PRLanguageEnGB;

        for (int i = 1; i < argc; i++) {
            NSString *arg = [NSString stringWithUTF8String:argv[i]];
            if ([arg isEqualToString:@"--headless"]) {
                headless = YES;
            } else if ([arg isEqualToString:@"--output"] && i + 1 < argc) {
                outputDir = [NSString stringWithUTF8String:argv[++i]];
            } else if ([arg isEqualToString:@"--target"] && i + 1 < argc) {
                targetPath = [NSString stringWithUTF8String:argv[++i]];
            } else if ([arg isEqualToString:@"--lang"] && i + 1 < argc) {
                NSString *lang = [NSString stringWithUTF8String:argv[++i]];
                if ([lang isEqualToString:@"th"] || [lang isEqualToString:@"th-TH"]) {
                    language = PRLanguageTh;
                }
            } else if ([arg isEqualToString:@"--no-quarantine-probe"]) {
                quarantineProbe = NO;
            } else if ([arg isEqualToString:@"--help"] || [arg isEqualToString:@"-h"]) {
                fprintf(stdout,
                        "Usage: iNIXParityRunner [--headless --output <dir>] [--target <path>] [--lang en-GB|th] [--no-quarantine-probe]\n");
                return 0;
            }
        }

        if (headless) {
            if (outputDir.length == 0) {
                outputDir = [NSTemporaryDirectory() stringByAppendingPathComponent:@"inix-parity-report"];
            }
            return PRRunHeadless(outputDir, targetPath, quarantineProbe, language);
        }

        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        PRAppDelegate *delegate = [[PRAppDelegate alloc] init];
        delegate.language = language;
        delegate.targetPath = targetPath;
        delegate.runQuarantineProbe = quarantineProbe;
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
