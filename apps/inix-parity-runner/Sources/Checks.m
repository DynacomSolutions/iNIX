#import "ParityRunner.h"
#import "ParityChecksLogic.h"
#import "PkgCheckLogic.h"
#import <CommonCrypto/CommonDigest.h>
#import <CoreText/CoreText.h>
#import <Security/Security.h>
#import <errno.h>
#include <math.h>
#import <mach/mach_time.h>
#import <signal.h>
#import <stdlib.h>
#import <string.h>
#import <sys/sysctl.h>
#import <unistd.h>

static const NSTimeInterval kPRCommandTimeoutSeconds = 60.0;

@interface PRCommandOutput : NSObject
@property (assign, nonatomic) int exitCode;
@property (copy, nonatomic) NSString *stdoutText;
@property (copy, nonatomic) NSString *stderrText;
@property (copy, nonatomic) NSString *combinedText;
@property (assign, nonatomic) BOOL failedToLaunch;
@property (assign, nonatomic) BOOL timedOut;
@end

@implementation PRCommandOutput
@end

static NSString *PRRedactHomePath(NSString *text) {
    if (text.length == 0) return @"";
    NSString *result = text;
    NSString *home = NSHomeDirectory();
    if (home.length > 1) {
        result = [result stringByReplacingOccurrencesOfString:home withString:@"~"];
    }
    NSError *regexErr = nil;
    NSRegularExpression *re = [NSRegularExpression regularExpressionWithPattern:@"/Users/[^/\\s\"':)\\]]+"
                                                                        options:0
                                                                          error:&regexErr];
    if (re) {
        result = [re stringByReplacingMatchesInString:result
                                              options:0
                                                range:NSMakeRange(0, result.length)
                                         withTemplate:@"~"];
    }
    return result;
}

static PRCommandOutput *PRRunCommandWithTimeoutInDirAndEnv(NSString *launchPath,
                                                           NSArray<NSString *> *arguments,
                                                           NSString * _Nullable workingDirectory,
                                                           NSTimeInterval timeoutSeconds,
                                                           NSDictionary<NSString *, NSString *> * _Nullable extraEnv) {
    PRCommandOutput *result = [[PRCommandOutput alloc] init];
    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:launchPath];
    task.arguments = arguments;
    if (workingDirectory.length > 0) {
        task.currentDirectoryURL = [NSURL fileURLWithPath:workingDirectory];
    }
    if (extraEnv.count > 0) {
        NSMutableDictionary<NSString *, NSString *> *merged =
            [[NSProcessInfo processInfo].environment mutableCopy];
        [merged addEntriesFromDictionary:extraEnv];
        task.environment = merged;
    }

    NSPipe *outPipe = [NSPipe pipe];
    NSPipe *errPipe = [NSPipe pipe];
    task.standardOutput = outPipe;
    task.standardError = errPipe;

    dispatch_semaphore_t exitSem = dispatch_semaphore_create(0);
    task.terminationHandler = ^(__unused NSTask *t) {
        dispatch_semaphore_signal(exitSem);
    };

    NSError *error = nil;
    if (![task launchAndReturnError:&error]) {
        result.failedToLaunch = YES;
        result.exitCode = -1;
        result.stdoutText = @"";
        result.stderrText = error.localizedDescription ?: @"Unable to launch process";
        result.combinedText = result.stderrText;
        return result;
    }

    __block NSData *outData = nil;
    __block NSData *errData = nil;
    NSFileHandle *outHandle = [outPipe fileHandleForReading];
    NSFileHandle *errHandle = [errPipe fileHandleForReading];

    dispatch_group_t ioGroup = dispatch_group_create();
    dispatch_queue_t ioQueue = dispatch_get_global_queue(QOS_CLASS_UTILITY, 0);

    dispatch_group_async(ioGroup, ioQueue, ^{
        @autoreleasepool {
            outData = [outHandle readDataToEndOfFile];
        }
    });
    dispatch_group_async(ioGroup, ioQueue, ^{
        @autoreleasepool {
            errData = [errHandle readDataToEndOfFile];
        }
    });

    dispatch_time_t deadline = dispatch_time(DISPATCH_TIME_NOW,
                                             (int64_t)(timeoutSeconds * (double)NSEC_PER_SEC));
    BOOL timedOut = (dispatch_semaphore_wait(exitSem, deadline) != 0);
    if (timedOut) {
        result.timedOut = YES;
        pid_t pid = task.processIdentifier;
        [task terminate];
        dispatch_time_t grace = dispatch_time(DISPATCH_TIME_NOW, 2 * (int64_t)NSEC_PER_SEC);
        if (dispatch_semaphore_wait(exitSem, grace) != 0 && pid > 0) {
            kill(pid, SIGKILL);
            dispatch_semaphore_wait(exitSem, dispatch_time(DISPATCH_TIME_NOW, 1 * (int64_t)NSEC_PER_SEC));
        }
    }

    // Drain concurrently read pipe data with a bounded wait so stray child FDs cannot hang.
    dispatch_group_wait(ioGroup, dispatch_time(DISPATCH_TIME_NOW, 2 * (int64_t)NSEC_PER_SEC));

    NSString *outStr = outData ? ([[NSString alloc] initWithData:outData encoding:NSUTF8StringEncoding] ?: @"") : @"";
    NSString *errStr = errData ? ([[NSString alloc] initWithData:errData encoding:NSUTF8StringEncoding] ?: @"") : @"";
    result.exitCode = timedOut ? -1 : task.terminationStatus;
    result.stdoutText = [outStr stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    result.stderrText = [errStr stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];

    NSMutableArray<NSString *> *parts = [NSMutableArray array];
    if (result.stdoutText.length > 0) [parts addObject:result.stdoutText];
    if (result.stderrText.length > 0) [parts addObject:result.stderrText];
    if (timedOut) {
        NSString *timeoutMsg = [NSString stringWithFormat:@"ERROR: command timed out after %.0fs and was terminated", timeoutSeconds];
        [parts addObject:timeoutMsg];
        result.stderrText = result.stderrText.length > 0
            ? [result.stderrText stringByAppendingFormat:@"\n%@", timeoutMsg]
            : timeoutMsg;
    }
    result.combinedText = [parts componentsJoinedByString:@"\n"];
    return result;
}

static PRCommandOutput *PRRunCommandWithTimeoutAndEnv(NSString *launchPath,
                                                      NSArray<NSString *> *arguments,
                                                      NSTimeInterval timeoutSeconds,
                                                      NSDictionary<NSString *, NSString *> * _Nullable extraEnv) {
    return PRRunCommandWithTimeoutInDirAndEnv(launchPath, arguments, nil, timeoutSeconds, extraEnv);
}

static PRCommandOutput *PRRunCommandWithTimeout(NSString *launchPath,
                                                NSArray<NSString *> *arguments,
                                                NSTimeInterval timeoutSeconds) {
    return PRRunCommandWithTimeoutInDirAndEnv(launchPath, arguments, nil, timeoutSeconds, nil);
}

static PRCommandOutput *PRRunCommand(NSString *launchPath, NSArray<NSString *> *arguments) {
    return PRRunCommandWithTimeoutInDirAndEnv(launchPath, arguments, nil, kPRCommandTimeoutSeconds, nil);
}

static NSString *PRHtmlEscape(NSString *value) {
    if (!value) return @"";
    NSMutableString *escaped = [value mutableCopy];
    [escaped replaceOccurrencesOfString:@"&" withString:@"&amp;" options:0 range:NSMakeRange(0, escaped.length)];
    [escaped replaceOccurrencesOfString:@"<" withString:@"&lt;" options:0 range:NSMakeRange(0, escaped.length)];
    [escaped replaceOccurrencesOfString:@">" withString:@"&gt;" options:0 range:NSMakeRange(0, escaped.length)];
    [escaped replaceOccurrencesOfString:@"\"" withString:@"&quot;" options:0 range:NSMakeRange(0, escaped.length)];
    [escaped replaceOccurrencesOfString:@"'" withString:@"&#39;" options:0 range:NSMakeRange(0, escaped.length)];
    return escaped;
}

static PRCheckStatus PRWorstStatus(PRCheckStatus a, PRCheckStatus b) {
    int (^rank)(PRCheckStatus) = ^int(PRCheckStatus s) {
        switch (s) {
            case PRCheckStatusFail: return 5;
            case PRCheckStatusWarn: return 4;
            case PRCheckStatusPartial: return 3;
            case PRCheckStatusNeedsHardware: return 3;
            case PRCheckStatusRunning: return 2;
            case PRCheckStatusPass: return 1;
            case PRCheckStatusSkipped: return 0;
            case PRCheckStatusPending: return 0;
        }
        return 0;
    };
    int ra = rank(a);
    int rb = rank(b);
    if (rb > ra) return b;
    if (rb == ra && b == PRCheckStatusPartial) return b;
    if (rb == ra && b == PRCheckStatusNeedsHardware && a != PRCheckStatusPartial) return b;
    return a;
}

static PRCheckStatus PRLogicCodeToCheckStatus(int code) {
    switch (code) {
        case PR_LOGIC_CODE_PASS: return PRCheckStatusPass;
        case PR_LOGIC_CODE_NEEDS_HARDWARE: return PRCheckStatusNeedsHardware;
        case PR_LOGIC_CODE_PARTIAL: return PRCheckStatusPartial;
        case PR_LOGIC_CODE_WARN: return PRCheckStatusWarn;
        case PR_LOGIC_CODE_FAIL: return PRCheckStatusFail;
    }
    return PRCheckStatusWarn;
}

/* Explicitly map PkgCheckLogic.h status integers to PRCheckStatus (never raw cast). */
static PRCheckStatus PRPkgStatusToCheckStatus(int pkgStatus) {
    return PRLogicCodeToCheckStatus(PRPkgStatusToLogicCode(pkgStatus));
}

static uint64_t PRMonotonicNowTicks(void) {
    return mach_absolute_time();
}

static double PRMonotonicElapsedMs(uint64_t startTicks) {
    uint64_t endTicks = mach_absolute_time();
    mach_timebase_info_data_t info;
    if (mach_timebase_info(&info) != KERN_SUCCESS) {
        return 0.0;
    }
    double ms = PRLogicDurationMsFromTicks(startTicks, endTicks, info.numer, info.denom);
    return PRLogicSanitizeDurationMs(ms);
}

static NSString *PRSHA256HexForData(NSData *data) {
    if (!data) return @"";
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, (CC_LONG)data.length, digest);
    NSMutableString *hex = [NSMutableString stringWithCapacity:CC_SHA256_DIGEST_LENGTH * 2];
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) {
        [hex appendFormat:@"%02x", digest[i]];
    }
    return hex;
}

/* Streaming 64 KiB SHA-256 update (no full-file RAM load or 32-bit length truncation). */
static BOOL PRSHA256UpdateFile(CC_SHA256_CTX *ctx, NSString *path) {
    FILE *fp = fopen(path.fileSystemRepresentation, "rb");
    if (!fp) return NO;
    unsigned char buf[65536];
    size_t n = 0;
    BOOL ok = YES;
    while ((n = fread(buf, 1, sizeof(buf), fp)) > 0) {
        CC_SHA256_Update(ctx, buf, (CC_LONG)n);
    }
    if (ferror(fp)) {
        ok = NO;
    }
    fclose(fp);
    return ok;
}

static NSData * _Nullable PRNormalizedPlistData(NSString *path) {
    NSData *raw = [NSData dataWithContentsOfFile:path];
    if (!raw) return nil;
    id obj = [NSPropertyListSerialization propertyListWithData:raw
                                                       options:NSPropertyListMutableContainersAndLeaves
                                                        format:NULL
                                                         error:nil];
    if (![obj isKindOfClass:[NSMutableDictionary class]]) return nil;
    NSMutableDictionary *dict = (NSMutableDictionary *)obj;
    BOOL modified = NO;
    for (NSString *k in @[@"BuildDate", @"CreationDate", @"com.apple.actool.compilation-results"]) {
        if ([k isEqualToString:@"com.apple.actool.compilation-results"] &&
            [dict[k] isKindOfClass:[NSMutableDictionary class]]) {
            NSMutableDictionary *sub = (NSMutableDictionary *)dict[k];
            if (sub[@"timestamp"] != nil) { [sub removeObjectForKey:@"timestamp"]; modified = YES; }
            if (sub[@"output-files"] != nil) { [sub removeObjectForKey:@"output-files"]; modified = YES; }
        } else if (dict[k] != nil) {
            [dict removeObjectForKey:k];
            modified = YES;
        }
    }
    /* Return nil if no volatile key was present so deterministic binary plists (e.g. VersionInfo.plist)
     * hash raw bytes identically on both Linux and macOS. */
    if (!modified) return nil;
    return [NSPropertyListSerialization dataWithPropertyList:dict
                                                      format:NSPropertyListXMLFormat_v1_0
                                                     options:0
                                                       error:nil];
}

static NSString *PRNormalizeSCNSourceURL(NSString *s) {
    if ([s hasPrefix:@"file://"] && [[s.lowercaseString pathExtension] isEqualToString:@"dae"]) {
        NSRange slash = [s rangeOfString:@"/" options:NSBackwardsSearch];
        if (slash.location != NSNotFound && slash.location + 1 < s.length) {
            return [@"file:///" stringByAppendingString:[s substringFromIndex:slash.location + 1]];
        }
    }
    return s;
}

static void PRAppendU64BE(NSMutableData *out, uint64_t value) {
    uint8_t buf[8];
    for (int i = 7; i >= 0; i--) {
        buf[i] = (uint8_t)(value & 0xffu);
        value >>= 8;
    }
    [out appendBytes:buf length:8];
}

static void PRAppendBytesTag(NSMutableData *out, uint8_t tag, NSData *bytes) {
    [out appendBytes:&tag length:1];
    PRAppendU64BE(out, (uint64_t)bytes.length);
    if (bytes.length > 0) {
        [out appendData:bytes];
    }
}

static BOOL PRParseISO8601Date(NSString *raw, NSTimeInterval *outAppleEpochSeconds) {
    NSISO8601DateFormatter *fmt = [[NSISO8601DateFormatter alloc] init];
    fmt.formatOptions = NSISO8601DateFormatWithInternetDateTime | NSISO8601DateFormatWithFractionalSeconds;
    NSDate *date = [fmt dateFromString:raw];
    if (!date) {
        fmt.formatOptions = NSISO8601DateFormatWithInternetDateTime;
        date = [fmt dateFromString:raw];
    }
    if (!date) return NO;
    *outAppleEpochSeconds = [date timeIntervalSinceReferenceDate];
    return YES;
}

/* Public-API XML plist parser using NSXMLParser so CF$UID dicts remain plain
 * NSDictionary (@{@"CF$UID": @(n)}) instead of being converted back into opaque
 * CFKeyedArchiverUID objects by NSPropertyListSerialization. */
@interface PRSCNXMLPlistParser : NSObject <NSXMLParserDelegate>
@property (strong, nonatomic) NSMutableArray *containerStack;
@property (strong, nonatomic) NSMutableArray<NSString *> *keyStack;
@property (strong, nonatomic) NSMutableString *textBuf;
@property (strong, nonatomic) id rootObject;
@property (assign, nonatomic) BOOL failed;
@property (assign, nonatomic) BOOL insidePlist;
@property (assign, nonatomic) BOOL insideScalar;
@property (copy, nonatomic) NSString *currentElement;
@end

@implementation PRSCNXMLPlistParser

- (instancetype)init {
    self = [super init];
    if (self) {
        _containerStack = [NSMutableArray array];
        _keyStack = [NSMutableArray array];
        _textBuf = [NSMutableString string];
    }
    return self;
}

- (void)attachValue:(id)val {
    if (self.containerStack.count == 0) {
        self.rootObject = val;
        return;
    }
    id parent = self.containerStack.lastObject;
    if ([parent isKindOfClass:[NSMutableArray class]]) {
        [(NSMutableArray *)parent addObject:val];
    } else if ([parent isKindOfClass:[NSMutableDictionary class]]) {
        NSString *key = self.keyStack.lastObject;
        if (!key) {
            self.failed = YES;
            return;
        }
        [self.keyStack removeLastObject];
        ((NSMutableDictionary *)parent)[key] = val;
    } else {
        self.failed = YES;
    }
}

- (void)parser:(NSXMLParser *)parser
didStartElement:(NSString *)elementName
  namespaceURI:(NSString *)namespaceURI
 qualifiedName:(NSString *)qName
    attributes:(NSDictionary<NSString *, NSString *> *)attributeDict {
    if (self.failed) { [parser abortParsing]; return; }
    if ([elementName isEqualToString:@"plist"]) {
        self.insidePlist = YES;
        return;
    }
    if (!self.insidePlist) {
        self.failed = YES;
        [parser abortParsing];
        return;
    }
    self.currentElement = elementName;
    if ([elementName isEqualToString:@"dict"]) {
        [self.containerStack addObject:[NSMutableDictionary dictionary]];
    } else if ([elementName isEqualToString:@"array"]) {
        [self.containerStack addObject:[NSMutableArray array]];
    } else if ([elementName isEqualToString:@"true"]) {
        [self attachValue:@YES];
    } else if ([elementName isEqualToString:@"false"]) {
        [self attachValue:@NO];
    } else if ([elementName isEqualToString:@"key"] ||
               [elementName isEqualToString:@"string"] ||
               [elementName isEqualToString:@"integer"] ||
               [elementName isEqualToString:@"real"] ||
               [elementName isEqualToString:@"data"] ||
               [elementName isEqualToString:@"date"]) {
        [self.textBuf setString:@""];
        self.insideScalar = YES;
    } else {
        self.failed = YES;
        [parser abortParsing];
    }
}

- (void)parser:(NSXMLParser *)parser foundCharacters:(NSString *)string {
    if (self.insideScalar) {
        [self.textBuf appendString:string];
    }
}

- (void)parser:(NSXMLParser *)parser
 didEndElement:(NSString *)elementName
  namespaceURI:(NSString *)namespaceURI
 qualifiedName:(NSString *)qName {
    if (self.failed) { [parser abortParsing]; return; }
    if ([elementName isEqualToString:@"plist"]) {
        self.insidePlist = NO;
        return;
    }
    if ([elementName isEqualToString:@"dict"] || [elementName isEqualToString:@"array"]) {
        if (self.containerStack.count == 0) {
            self.failed = YES;
            [parser abortParsing];
            return;
        }
        id finished = self.containerStack.lastObject;
        [self.containerStack removeLastObject];
        [self attachValue:finished];
        return;
    }
    if ([elementName isEqualToString:@"true"] || [elementName isEqualToString:@"false"]) {
        return;
    }
    if ([elementName isEqualToString:@"key"]) {
        self.insideScalar = NO;
        [self.keyStack addObject:[self.textBuf copy]];
        return;
    }
    if ([elementName isEqualToString:@"string"]) {
        self.insideScalar = NO;
        [self attachValue:[self.textBuf copy]];
        return;
    }
    if ([elementName isEqualToString:@"integer"]) {
        self.insideScalar = NO;
        NSString *trimmed = [self.textBuf stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        NSScanner *sc = [NSScanner scannerWithString:trimmed];
        long long iv = 0;
        if (![sc scanLongLong:&iv] || !sc.isAtEnd) {
            self.failed = YES;
            [parser abortParsing];
            return;
        }
        [self attachValue:@(iv)];
        return;
    }
    if ([elementName isEqualToString:@"real"]) {
        self.insideScalar = NO;
        NSString *trimmed = [self.textBuf stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        NSScanner *sc = [NSScanner scannerWithString:trimmed];
        double dv = 0.0;
        if (![sc scanDouble:&dv] || !sc.isAtEnd) {
            self.failed = YES;
            [parser abortParsing];
            return;
        }
        [self attachValue:@(dv)];
        return;
    }
    if ([elementName isEqualToString:@"data"]) {
        self.insideScalar = NO;
        NSData *decoded = [[NSData alloc] initWithBase64EncodedString:self.textBuf
                                                              options:NSDataBase64DecodingIgnoreUnknownCharacters];
        if (!decoded) {
            self.failed = YES;
            [parser abortParsing];
            return;
        }
        [self attachValue:decoded];
        return;
    }
    if ([elementName isEqualToString:@"date"]) {
        self.insideScalar = NO;
        NSString *trimmed = [self.textBuf stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        NSTimeInterval secs = 0.0;
        if (!PRParseISO8601Date(trimmed, &secs)) {
            self.failed = YES;
            [parser abortParsing];
            return;
        }
        [self attachValue:[NSDate dateWithTimeIntervalSinceReferenceDate:secs]];
        return;
    }
    self.failed = YES;
    [parser abortParsing];
}

- (void)parser:(NSXMLParser *)parser parseErrorOccurred:(NSError *)parseError {
    (void)parser;
    (void)parseError;
    self.failed = YES;
}

@end

static BOOL PREncodeCanonicalSCNValue(NSMutableData *out, id value) {
    if (!value) return NO;
    if ([value isKindOfClass:[NSNumber class]]) {
        NSNumber *num = (NSNumber *)value;
        CFTypeID tid = CFGetTypeID((__bridge CFTypeRef)num);
        if (tid == CFBooleanGetTypeID()) {
            uint8_t pair[2] = {'B', num.boolValue ? 1 : 0};
            [out appendBytes:pair length:2];
            return YES;
        }
        const char *ot = num.objCType;
        if (ot && (strcmp(ot, "f") == 0 || strcmp(ot, "d") == 0)) {
            double dv = num.doubleValue;
            if (dv == 0.0) dv = 0.0; // normalize -0.0 to +0.0
            uint64_t bits = 0;
            memcpy(&bits, &dv, sizeof(bits));
            uint8_t tag = 'F';
            [out appendBytes:&tag length:1];
            PRAppendU64BE(out, bits);
            return YES;
        }
        uint64_t iv = (uint64_t)num.longLongValue;
        uint8_t tag = 'I';
        [out appendBytes:&tag length:1];
        PRAppendU64BE(out, iv);
        return YES;
    }
    if ([value isKindOfClass:[NSString class]]) {
        NSString *norm = PRNormalizeSCNSourceURL((NSString *)value);
        NSData *utf8 = [norm dataUsingEncoding:NSUTF8StringEncoding];
        if (!utf8) return NO;
        PRAppendBytesTag(out, 'S', utf8);
        return YES;
    }
    if ([value isKindOfClass:[NSData class]]) {
        NSData *data = (NSData *)value;
        if (data.length >= 8 && memcmp(data.bytes, "bplist00", 8) == 0) {
            id nestedObj = [NSPropertyListSerialization propertyListWithData:data
                                                                     options:NSPropertyListImmutable
                                                                      format:NULL
                                                                       error:nil];
            if (nestedObj) {
                NSData *nestedXML = [NSPropertyListSerialization dataWithPropertyList:nestedObj
                                                                               format:NSPropertyListXMLFormat_v1_0
                                                                              options:0
                                                                                error:nil];
                if (nestedXML) {
                    PRSCNXMLPlistParser *nd = [[PRSCNXMLPlistParser alloc] init];
                    NSXMLParser *np = [[NSXMLParser alloc] initWithData:nestedXML];
                    np.delegate = nd;
                    if ([np parse] && !nd.failed && nd.rootObject) {
                        uint8_t ptag = 'P';
                        [out appendBytes:&ptag length:1];
                        return PREncodeCanonicalSCNValue(out, nd.rootObject);
                    }
                }
            }
        }
        PRAppendBytesTag(out, 'D', data);
        return YES;
    }
    if ([value isKindOfClass:[NSDate class]]) {
        double secs = [(NSDate *)value timeIntervalSinceReferenceDate];
        if (secs == 0.0) secs = 0.0;
        uint64_t bits = 0;
        memcpy(&bits, &secs, sizeof(bits));
        uint8_t tag = 'T';
        [out appendBytes:&tag length:1];
        PRAppendU64BE(out, bits);
        return YES;
    }
    if ([value isKindOfClass:[NSArray class]]) {
        NSArray *arr = (NSArray *)value;
        uint8_t tag = 'A';
        [out appendBytes:&tag length:1];
        PRAppendU64BE(out, (uint64_t)arr.count);
        for (id elem in arr) {
            if (!PREncodeCanonicalSCNValue(out, elem)) return NO;
        }
        return YES;
    }
    if ([value isKindOfClass:[NSDictionary class]]) {
        NSDictionary *dict = (NSDictionary *)value;
        NSArray *keys = [dict.allKeys sortedArrayUsingComparator:^NSComparisonResult(id a, id b) {
            if (![a isKindOfClass:[NSString class]] || ![b isKindOfClass:[NSString class]]) {
                return NSOrderedSame;
            }
            const char *sa = [(NSString *)a UTF8String];
            const char *sb = [(NSString *)b UTF8String];
            if (!sa || !sb) return NSOrderedSame;
            int cmp = strcmp(sa, sb);
            if (cmp < 0) return NSOrderedAscending;
            if (cmp > 0) return NSOrderedDescending;
            return NSOrderedSame;
        }];
        uint8_t tag = 'M';
        [out appendBytes:&tag length:1];
        PRAppendU64BE(out, (uint64_t)keys.count);
        for (id keyObj in keys) {
            if (![keyObj isKindOfClass:[NSString class]]) return NO;
            NSString *k = (NSString *)keyObj;
            NSData *kutf8 = [k dataUsingEncoding:NSUTF8StringEncoding];
            if (!kutf8) return NO;
            PRAppendBytesTag(out, 'K', kutf8);
            if (!PREncodeCanonicalSCNValue(out, dict[k])) return NO;
        }
        return YES;
    }
    // Never silently drop unknown object types.
    return NO;
}

static NSData * _Nullable PRCanonicalSCNData(NSString *path) {
    NSData *raw = [NSData dataWithContentsOfFile:path];
    if (!raw) return nil;
    id plistObj = [NSPropertyListSerialization propertyListWithData:raw
                                                            options:NSPropertyListImmutable
                                                             format:NULL
                                                              error:nil];
    if (!plistObj) return nil;
    NSData *xmlData = [NSPropertyListSerialization dataWithPropertyList:plistObj
                                                                 format:NSPropertyListXMLFormat_v1_0
                                                                options:0
                                                                  error:nil];
    if (!xmlData) return nil;
    PRSCNXMLPlistParser *delegate = [[PRSCNXMLPlistParser alloc] init];
    NSXMLParser *parser = [[NSXMLParser alloc] initWithData:xmlData];
    parser.delegate = delegate;
    if (![parser parse] || delegate.failed || !delegate.rootObject) {
        return nil;
    }
    NSMutableData *out = [NSMutableData dataWithBytes:"INIXSCN1" length:8];
    if (!PREncodeCanonicalSCNValue(out, delegate.rootObject)) {
        return nil;
    }
    return out;
}

static NSString * _Nullable PRSHA256HexForPath(NSString *path) {
    NSFileManager *fm = [NSFileManager defaultManager];
    BOOL isDir = NO;
    if (![fm fileExistsAtPath:path isDirectory:&isDir]) {
        return nil;
    }
    if (!isDir) {
        NSString *ext = [path.pathExtension lowercaseString];
        if ([ext isEqualToString:@"scn"]) {
            NSData *canon = PRCanonicalSCNData(path);
            if (!canon) return nil;
            return PRSHA256HexForData(canon);
        }
        if ([ext isEqualToString:@"plist"]) {
            NSData *norm = PRNormalizedPlistData(path);
            if (norm) return PRSHA256HexForData(norm);
        }
        CC_SHA256_CTX ctx;
        CC_SHA256_Init(&ctx);
        if (!PRSHA256UpdateFile(&ctx, path)) {
            return nil;
        }
        unsigned char digest[CC_SHA256_DIGEST_LENGTH];
        CC_SHA256_Final(digest, &ctx);
        NSMutableString *hex = [NSMutableString stringWithCapacity:CC_SHA256_DIGEST_LENGTH * 2];
        for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) {
            [hex appendFormat:@"%02x", digest[i]];
        }
        return hex;
    }

    NSDirectoryEnumerator *enumerator = [fm enumeratorAtPath:path];
    NSMutableArray<NSString *> *relFiles = [NSMutableArray array];
    NSString *rel = nil;
    while ((rel = [enumerator nextObject]) != nil) {
        NSString *full = [path stringByAppendingPathComponent:rel];
        BOOL subDir = NO;
        if ([fm fileExistsAtPath:full isDirectory:&subDir] && !subDir) {
            [relFiles addObject:rel];
        }
    }
    [relFiles sortUsingSelector:@selector(compare:)];
    if (relFiles.count == 0) {
        return nil;
    }

    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    for (NSString *relPath in relFiles) {
        NSData *nameData = [relPath dataUsingEncoding:NSUTF8StringEncoding];
        if (nameData.length > 0) {
            CC_SHA256_Update(&ctx, nameData.bytes, (CC_LONG)nameData.length);
        }
        unsigned char sep = 0;
        CC_SHA256_Update(&ctx, &sep, 1);
        NSString *fullPath = [path stringByAppendingPathComponent:relPath];
        if ([[fullPath.pathExtension lowercaseString] isEqualToString:@"plist"]) {
            NSData *norm = PRNormalizedPlistData(fullPath);
            if (norm) {
                CC_SHA256_Update(&ctx, norm.bytes, (CC_LONG)norm.length);
                continue;
            }
        }
        if (!PRSHA256UpdateFile(&ctx, fullPath)) {
            return nil;
        }
    }
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(digest, &ctx);
    NSMutableString *hex = [NSMutableString stringWithCapacity:CC_SHA256_DIGEST_LENGTH * 2];
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) {
        [hex appendFormat:@"%02x", digest[i]];
    }
    return hex;
}

/* Stream a file in 64 KiB chunks (with 3-byte overlap) scanning for "s8ch" ticket magic. */
static BOOL PRFileContainsStaplerMagic(NSString *path) {
    FILE *fp = fopen(path.fileSystemRepresentation, "rb");
    if (!fp) return NO;
    unsigned char buf[65540];
    size_t carry = 0;
    size_t n = 0;
    BOOL found = NO;
    while ((n = fread(buf + carry, 1, 65536, fp)) > 0) {
        size_t total = carry + n;
        if (PRLogicBufferContainsStaplerMagic(buf, total)) {
            found = YES;
            break;
        }
        if (total >= 3) {
            memmove(buf, buf + total - 3, 3);
            carry = 3;
        } else {
            carry = total;
        }
    }
    fclose(fp);
    return found;
}

static BOOL PRFileHasHeaderMagic(NSString *path, int (*validator)(const unsigned char *, size_t)) {
    FILE *fp = fopen(path.fileSystemRepresentation, "rb");
    if (!fp) return NO;
    unsigned char hdr[16];
    size_t n = fread(hdr, 1, sizeof(hdr), fp);
    fclose(fp);
    return validator(hdr, n) ? YES : NO;
}

static BOOL PRFileHasUdifTrailer(NSString *path) {
    FILE *fp = fopen(path.fileSystemRepresentation, "rb");
    if (!fp) return NO;
    if (fseeko(fp, -512, SEEK_END) != 0) {
        fclose(fp);
        return NO;
    }
    unsigned char trailer[512];
    size_t n = fread(trailer, 1, sizeof(trailer), fp);
    fclose(fp);
    return PRLogicIsUdifTrailerValid(trailer, n) ? YES : NO;
}

static BOOL PRInspectLocalStapledTicket(NSString *targetPath, PRLogicOfflineTargetKind kind, NSString **reasonOut) {
    NSFileManager *fm = [NSFileManager defaultManager];
    if (kind == PR_OFFLINE_TARGET_APP) {
        NSString *codeResourcesPath = [targetPath stringByAppendingPathComponent:@"Contents/CodeResources"];
        if ([fm fileExistsAtPath:codeResourcesPath]) {
            if (PRFileContainsStaplerMagic(codeResourcesPath)) {
                if (reasonOut) *reasonOut = @"Contents/CodeResources contains stapled s8ch ticket marker";
                return YES;
            }
            if (reasonOut) *reasonOut = @"Contents/CodeResources present without stapled s8ch ticket marker";
            return NO;
        }
        if (reasonOut) *reasonOut = @"no Contents/CodeResources in .app bundle";
        return NO;
    }
    if (kind == PR_OFFLINE_TARGET_PKG) {
        if (!PRFileHasHeaderMagic(targetPath, PRLogicIsXarHeaderValid)) {
            if (reasonOut) *reasonOut = @"file does not start with xar! header";
            return NO;
        }
        if (PRFileContainsStaplerMagic(targetPath)) {
            if (reasonOut) *reasonOut = @"valid XAR .pkg containing embedded s8ch ticket marker";
            return YES;
        }
        if (reasonOut) *reasonOut = @"valid XAR .pkg without embedded s8ch ticket marker";
        return NO;
    }
    if (kind == PR_OFFLINE_TARGET_DMG) {
        if (!PRFileHasUdifTrailer(targetPath)) {
            if (reasonOut) *reasonOut = @"file missing UDIF koly trailer";
            return NO;
        }
        if (PRFileContainsStaplerMagic(targetPath)) {
            if (reasonOut) *reasonOut = @"valid UDIF .dmg containing embedded s8ch ticket marker";
            return YES;
        }
        if (reasonOut) *reasonOut = @"valid UDIF .dmg without embedded s8ch ticket marker";
        return NO;
    }
    if (reasonOut) *reasonOut = @"unsupported target type";
    return NO;
}

static NSDictionary<NSString *, id> *PRLoadBundledOracleManifest(void) {
    NSString *resPath = [NSBundle mainBundle].resourcePath;
    if (resPath.length == 0) return @{};
    NSString *manifestPath = [resPath stringByAppendingPathComponent:@"fixtures/oracle-digests.json"];
    NSData *data = [NSData dataWithContentsOfFile:manifestPath];
    if (!data) return @{};
    NSDictionary *parsed = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    if (![parsed isKindOfClass:[NSDictionary class]]) return @{};
    NSDictionary *oracles = parsed[@"oracles"];
    return [oracles isKindOfClass:[NSDictionary class]] ? oracles : @{};
}

static NSString *PRHostChipModel(void) {
    char buf[256];
    size_t len = sizeof(buf);
    if (sysctlbyname("machdep.cpu.brand_string", buf, &len, NULL, 0) == 0 && len > 0) {
        buf[sizeof(buf) - 1] = '\0';
        NSString *brand = [NSString stringWithUTF8String:buf];
        NSString *trimmed = [brand stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        if (trimmed.length > 0) {
            return trimmed;
        }
    }
    return @"";
}

static BOOL PRIsFullXcodeDeveloperDir(NSString * _Nullable devDir) {
    if (devDir.length == 0) return NO;
    NSString *xcodebuildPath = [devDir stringByAppendingPathComponent:@"usr/bin/xcodebuild"];
    return [[NSFileManager defaultManager] isExecutableFileAtPath:xcodebuildPath];
}

static NSString * _Nullable PRResolveXcodeDeveloperDir(void) {
    static NSString *cachedDevDir = nil;
    @synchronized ([PRRunner class]) {
        if (cachedDevDir.length > 0) {
            return cachedDevDir;
        }

        NSFileManager *fm = [NSFileManager defaultManager];

        // a. DEVELOPER_DIR environment variable (also accepts an .app bundle root)
        NSString *rawEnvDir = [[NSProcessInfo processInfo].environment[@"DEVELOPER_DIR"]
            stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        NSString *envDir = rawEnvDir;
        BOOL envDirectValid = PRIsFullXcodeDeveloperDir(rawEnvDir);
        NSString *envBundleDevDir = nil;
        BOOL envBundleValid = NO;
        if (!envDirectValid && rawEnvDir.length > 0) {
            NSString *trimmedPath = rawEnvDir;
            while (trimmedPath.length > 1 && [trimmedPath hasSuffix:@"/"]) {
                trimmedPath = [trimmedPath substringToIndex:trimmedPath.length - 1];
            }
            if ([trimmedPath hasSuffix:@".app"]) {
                envBundleDevDir = [trimmedPath stringByAppendingPathComponent:@"Contents/Developer"];
                envBundleValid = PRIsFullXcodeDeveloperDir(envBundleDevDir);
            }
        }
        int envKind = PRLogicClassifyEnvDeveloperDir(rawEnvDir.length > 0 ? rawEnvDir.UTF8String : NULL,
                                                     envDirectValid ? 1 : 0,
                                                     envBundleValid ? 1 : 0);
        BOOL envValid = (envKind != 0);
        if (envKind == 2) {
            envDir = envBundleDevDir;
        }

        // b. xcode-select -p (rejects /Library/Developer/CommandLineTools lacking xcodebuild)
        PRCommandOutput *xs = PRRunCommandWithTimeout(@"/usr/bin/xcode-select", @[@"-p"], 5.0);
        NSString *xsDir = (!xs.failedToLaunch && !xs.timedOut && xs.exitCode == 0) ? xs.stdoutText : nil;
        BOOL xsValid = PRIsFullXcodeDeveloperDir(xsDir);

        // c. Scan /Applications for Xcode.app first, then Xcode*.app sorted descending
        NSString *appsBestDevDir = nil;
        NSArray<NSString *> *appEntries = [fm contentsOfDirectoryAtPath:@"/Applications" error:nil];
        if (appEntries.count > 0) {
            NSMutableArray<NSString *> *candidates = [NSMutableArray array];
            for (NSString *entry in appEntries) {
                if (PRLogicIsXcodeAppBundleName(entry.UTF8String)) {
                    [candidates addObject:entry];
                }
            }
            [candidates sortUsingComparator:^NSComparisonResult(NSString *a, NSString *b) {
                int cmp = PRLogicCompareXcodeAppNamesDesc(a.UTF8String, b.UTF8String);
                if (cmp < 0) return NSOrderedAscending;
                if (cmp > 0) return NSOrderedDescending;
                return NSOrderedSame;
            }];
            for (NSString *entry in candidates) {
                NSString *devDir = [[@"/Applications" stringByAppendingPathComponent:entry]
                    stringByAppendingPathComponent:@"Contents/Developer"];
                if (PRIsFullXcodeDeveloperDir(devDir)) {
                    appsBestDevDir = devDir;
                    break;
                }
            }
        }

        const char *selected = PRLogicSelectXcodeDeveloperDir(
            envDir.length > 0 ? envDir.UTF8String : NULL,
            envValid ? 1 : 0,
            xsDir.length > 0 ? xsDir.UTF8String : NULL,
            xsValid ? 1 : 0,
            appsBestDevDir.length > 0 ? appsBestDevDir.UTF8String : NULL,
            appsBestDevDir.length > 0 ? 1 : 0);
        if (selected != NULL) {
            cachedDevDir = [NSString stringWithUTF8String:selected];
        }
        return cachedDevDir;
    }
}

static NSDictionary<NSString *, NSString *> * _Nullable PRXcodeDeveloperDirEnv(void) {
    NSString *devDir = PRResolveXcodeDeveloperDir();
    return devDir.length > 0 ? @{@"DEVELOPER_DIR": devDir} : nil;
}

static NSString *PRXcodeVersionString(void) {
    NSDictionary<NSString *, NSString *> *extraEnv = PRXcodeDeveloperDirEnv();
    PRCommandOutput *out = PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcodebuild", @[@"-version"], 10.0, extraEnv);
    if (out.failedToLaunch || out.timedOut || out.exitCode != 0 || out.stdoutText.length == 0) {
        return @"unavailable";
    }
    NSArray<NSString *> *lines = [out.stdoutText componentsSeparatedByString:@"\n"];
    return [[lines componentsJoinedByString:@" · "] stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
}

static BOOL PRWriteTextFile(NSString *path, NSString *content, NSError **error) {
    NSString *dir = [path stringByDeletingLastPathComponent];
    NSFileManager *fm = [NSFileManager defaultManager];
    if (![fm createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:error]) {
        return NO;
    }
    return [content writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:error];
}

static NSString *PRNowISO8601(void) {
    NSISO8601DateFormatter *fmt = [[NSISO8601DateFormatter alloc] init];
    return [fmt stringFromDate:[NSDate date]];
}

@implementation PRCheckResult

- (instancetype)initWithID:(NSString *)checkID titleKey:(NSString *)titleKey summaryKey:(NSString *)summaryKey {
    self = [super init];
    if (self) {
        _checkID = [checkID copy];
        _titleKey = [titleKey copy];
        _summaryKey = [summaryKey copy];
        _status = PRCheckStatusPending;
        _diagnostics = @"";
        _durationSeconds = 0.0;
        _durationMs = 0.0;
        _sha256 = nil;
        _metadata = nil;
        _expanded = NO;
    }
    return self;
}

- (NSDictionary<NSString *, id> *)toDictionaryForLanguage:(PRLanguage)language {
    double cleanMs = PRLogicSanitizeDurationMs(self.durationMs > 0.0 ? self.durationMs : (self.durationSeconds * 1000.0));
    NSMutableDictionary<NSString *, id> *dict = [@{
        @"id": self.checkID,
        @"title": [PRLocalizer text:self.titleKey language:language],
        @"status": [PRLocalizer statusKey:self.status],
        @"statusLabel": [PRLocalizer statusLabel:self.status language:language],
        @"summary": PRRedactHomePath(self.summaryDetail ?: [PRLocalizer text:self.summaryKey language:language]),
        @"durationSeconds": @(self.durationSeconds),
        @"duration_ms": @(cleanMs),
        @"sha256": (self.sha256.length > 0) ? self.sha256 : [NSNull null],
        @"diagnostics": PRRedactHomePath(self.diagnostics ?: @""),
    } mutableCopy];
    if (self.metadata.count > 0) {
        dict[@"metadata"] = self.metadata;
    }
    return dict;
}

@end

static NSString * _Nullable PRResolveExpectedTeamID(void) {
    NSString *envTeam = [NSProcessInfo processInfo].environment[@"INIX_EXPECTED_TEAM_ID"];
    if (envTeam.length > 0) {
        return [envTeam stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    }
    SecCodeRef selfCode = NULL;
    if (SecCodeCopySelf(kSecCSDefaultFlags, &selfCode) != errSecSuccess || selfCode == NULL) {
        return nil;
    }
    CFDictionaryRef info = NULL;
    OSStatus st = SecCodeCopySigningInformation(selfCode, kSecCSSigningInformation, &info);
    CFRelease(selfCode);
    if (st != errSecSuccess || info == NULL) {
        return nil;
    }
    NSDictionary *dict = (__bridge_transfer NSDictionary *)info;
    id raw = dict[(__bridge NSString *)kSecCodeInfoTeamIdentifier];
    return [raw isKindOfClass:[NSString class]] ? (NSString *)raw : nil;
}

static NSArray<NSString *> *PRDiscoverVerificationTargets(NSString *selfBundle, NSArray<NSString *> * _Nullable explicitTargetPaths) {
    NSMutableArray<NSString *> *targets = [NSMutableArray array];
    __block NSUInteger autoPkgCount = 0;
    BOOL (^addUnique)(NSString *, BOOL) = ^BOOL(NSString *candidate, BOOL isExplicit) {
        if (candidate.length == 0 || [targets containsObject:candidate]) return NO;
        BOOL isPkg = PRPkgHasExtension(candidate.lastPathComponent.UTF8String, "pkg");
        if (!isExplicit && isPkg && autoPkgCount >= PR_MAX_DISCOVERED_PKG_TARGETS) return NO;
        [targets addObject:candidate];
        if (!isExplicit && isPkg) autoPkgCount++;
        return YES;
    };

    if ([selfBundle hasSuffix:@".app"]) {
        addUnique(selfBundle, YES);
    }
    for (NSString *explicitPath in explicitTargetPaths) {
        if (explicitPath.length > 0) {
            addUnique(explicitPath, YES);
        }
    }

    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *envPkg = [NSProcessInfo processInfo].environment[@"INIX_PKG_TARGET"];
    if (envPkg.length > 0 && [fm fileExistsAtPath:envPkg]) {
        addUnique(envPkg, YES);
    }

    // Auto-discover bundled fixtures inside Contents/Resources/Fixtures/ (capped)
    if ([selfBundle hasSuffix:@".app"]) {
        NSString *fixturesDir = [selfBundle stringByAppendingPathComponent:@"Contents/Resources/Fixtures"];
        NSArray<NSString *> *entries = [[fm contentsOfDirectoryAtPath:fixturesDir error:nil] sortedArrayUsingSelector:@selector(compare:)];
        for (NSString *name in entries) {
            const char *cname = name.UTF8String;
            if (PRPkgHasExtension(cname, "pkg") || PRPkgHasExtension(cname, "dmg")) {
                addUnique([fixturesDir stringByAppendingPathComponent:name], NO);
            }
        }

        // Auto-discover adjacent iNIX/Parity .pkg installers beside the .app bundle (capped)
        NSString *parentDir = [selfBundle stringByDeletingLastPathComponent];
        NSArray<NSString *> *siblings = [[fm contentsOfDirectoryAtPath:parentDir error:nil] sortedArrayUsingSelector:@selector(compare:)];
        for (NSString *name in siblings) {
            if (PRIsAdjacentPkgCandidate(name.UTF8String)) {
                addUnique([parentDir stringByAppendingPathComponent:name], NO);
            }
        }
    }

    return targets;
}

@implementation PRRunner

+ (NSArray<PRCheckResult *> *)defaultChecks {
    return @[
        [[PRCheckResult alloc] initWithID:@"env_hardware"
                                 titleKey:@"check.env.title"
                               summaryKey:@"check.env.summary"],
        [[PRCheckResult alloc] initWithID:@"self_bundle"
                                 titleKey:@"check.bundle.title"
                               summaryKey:@"check.bundle.summary"],
        [[PRCheckResult alloc] initWithID:@"gatekeeper_signing"
                                 titleKey:@"check.gatekeeper.title"
                               summaryKey:@"check.gatekeeper.summary"],
        [[PRCheckResult alloc] initWithID:@"gk_mac_pkg_trust"
                                 titleKey:@"check.pkg_trust.title"
                               summaryKey:@"check.pkg_trust.summary"],
        [[PRCheckResult alloc] initWithID:@"gk_mac_offline"
                                 titleKey:@"check.offline.title"
                               summaryKey:@"check.offline.summary"],
        [[PRCheckResult alloc] initWithID:@"xcode_resource_oracles"
                                 titleKey:@"check.oracles.title"
                               summaryKey:@"check.oracles.summary"],
        [[PRCheckResult alloc] initWithID:@"gui_display"
                                 titleKey:@"check.gui.title"
                               summaryKey:@"check.gui.summary"],
        [[PRCheckResult alloc] initWithID:@"simulator_simctl"
                                 titleKey:@"check.simctl.title"
                               summaryKey:@"check.simctl.summary"],
        [[PRCheckResult alloc] initWithID:@"perf_baseline"
                                 titleKey:@"check.perf.title"
                               summaryKey:@"check.perf.summary"],
    ];
}

+ (NSDictionary<NSString *, id> *)collectHostMetadata {
    NSProcessInfo *pi = [NSProcessInfo processInfo];
    PRCommandOutput *archOut = PRRunCommandWithTimeout(@"/usr/bin/uname", @[@"-m"], 5.0);
    NSString *arch = archOut.stdoutText.length > 0 ? archOut.stdoutText : @"unknown";
    NSString *chip = PRHostChipModel();
    NSString *osVer = pi.operatingSystemVersionString ?: @"unknown";
    NSString *xcodeVer = PRXcodeVersionString();
    BOOL isAppleSilicon = PRLogicHostIsAppleSilicon(arch.UTF8String, chip.UTF8String) ? YES : NO;
    return @{
        @"arch": arch,
        @"chipModel": chip.length > 0 ? chip : @"unknown",
        @"osVersion": osVer,
        @"xcodeVersion": xcodeVer,
        @"isAppleSilicon": @(isAppleSilicon),
    };
}

+ (PRCheckResult *)runCheckWithID:(NSString *)checkID
                       targetPath:(nullable NSString *)targetPath
               runQuarantineProbe:(BOOL)runQuarantineProbe
                         language:(PRLanguage)language
                       windowInfo:(nullable NSDictionary<NSString *, id> *)windowInfo {
    NSArray<NSString *> *paths = targetPath.length > 0 ? @[targetPath] : nil;
    return [self runCheckWithID:checkID
                    targetPaths:paths
             runQuarantineProbe:runQuarantineProbe
                       language:language
                     windowInfo:windowInfo];
}

+ (PRCheckResult *)runCheckWithID:(NSString *)checkID
                      targetPaths:(nullable NSArray<NSString *> *)targetPaths
               runQuarantineProbe:(BOOL)runQuarantineProbe
                         language:(PRLanguage)language
                       windowInfo:(nullable NSDictionary<NSString *, id> *)windowInfo {
    (void)language;
    NSArray<NSString *> *cleanExplicitPaths = targetPaths ?: @[];
    uint64_t startTicks = PRMonotonicNowTicks();
    PRCheckResult *check = nil;
    for (PRCheckResult *item in [self defaultChecks]) {
        if ([item.checkID isEqualToString:checkID]) {
            check = item;
            break;
        }
    }
    if (!check) {
        check = [[PRCheckResult alloc] initWithID:checkID titleKey:checkID summaryKey:checkID];
    }

    NSMutableArray<NSString *> *log = [NSMutableArray array];
    PRCheckStatus status = PRCheckStatusPass;
    NSString *detail = nil;
    NSString *checkSHA256 = nil;
    NSDictionary<NSString *, id> *checkMeta = nil;

    if ([checkID isEqualToString:@"env_hardware"]) {
        PRCommandOutput *sw = PRRunCommand(@"/usr/bin/sw_vers", @[]);
        [log addObject:[NSString stringWithFormat:@"$ sw_vers (exit %d)\n%@", sw.exitCode, sw.combinedText]];

        PRCommandOutput *arch = PRRunCommand(@"/usr/bin/uname", @[@"-m"]);
        [log addObject:[NSString stringWithFormat:@"$ uname -m (exit %d)\n%@", arch.exitCode, arch.combinedText]];
        BOOL isArm64 = [arch.stdoutText isEqualToString:@"arm64"];
        if (!isArm64) {
            status = PRWorstStatus(status, PRCheckStatusWarn);
        }

        PRCommandOutput *spctl = PRRunCommand(@"/usr/sbin/spctl", @[@"--status"]);
        [log addObject:[NSString stringWithFormat:@"$ spctl --status (exit %d)\n%@", spctl.exitCode, spctl.combinedText]];

        PRCommandOutput *csr = PRRunCommand(@"/usr/bin/csrutil", @[@"status"]);
        [log addObject:[NSString stringWithFormat:@"$ csrutil status (exit %d)\n%@", csr.exitCode, csr.combinedText]];

        PRCommandOutput *xcodeSelect = PRRunCommand(@"/usr/bin/xcode-select", @[@"-p"]);
        [log addObject:[NSString stringWithFormat:@"$ xcode-select -p (exit %d)\n%@", xcodeSelect.exitCode, xcodeSelect.combinedText]];
        NSString *resolvedDevDir = PRResolveXcodeDeveloperDir();
        if (resolvedDevDir.length > 0 && ![resolvedDevDir isEqualToString:xcodeSelect.stdoutText]) {
            [log addObject:[NSString stringWithFormat:@"Resolved Xcode DEVELOPER_DIR: %@", resolvedDevDir]];
        }
        if (xcodeSelect.exitCode != 0 && resolvedDevDir.length == 0) {
            status = PRWorstStatus(status, PRCheckStatusWarn);
        }

        NSString *versionLine = [[sw.stdoutText componentsSeparatedByString:@"\n"] componentsJoinedByString:@" · "];
        detail = [NSString stringWithFormat:@"%@ · arch=%@ · spctl=%@",
                  versionLine.length > 0 ? versionLine : @"macOS",
                  arch.stdoutText.length > 0 ? arch.stdoutText : @"unknown",
                  spctl.combinedText.length > 0 ? spctl.combinedText : @"unknown"];
    } else if ([checkID isEqualToString:@"self_bundle"]) {
        NSBundle *bundle = [NSBundle mainBundle];
        NSString *bundlePath = bundle.bundlePath;
        NSString *execPath = bundle.executablePath ?: @"";
        NSString *plistPath = [bundlePath stringByAppendingPathComponent:@"Contents/Info.plist"];
        NSString *iconPath = [bundlePath stringByAppendingPathComponent:@"Contents/Resources/AppIcon.icns"];
        NSString *enPath = [bundlePath stringByAppendingPathComponent:@"Contents/Resources/en-GB.lproj/Localizable.strings"];
        NSString *thPath = [bundlePath stringByAppendingPathComponent:@"Contents/Resources/th.lproj/Localizable.strings"];
        NSFileManager *fm = [NSFileManager defaultManager];

        [log addObject:[NSString stringWithFormat:@"Bundle: %@", bundlePath]];
        [log addObject:[NSString stringWithFormat:@"Executable: %@", execPath]];

        if ([fm fileExistsAtPath:execPath]) {
            PRCommandOutput *fileOut = PRRunCommand(@"/usr/bin/file", @[execPath]);
            [log addObject:[NSString stringWithFormat:@"$ file (exit %d)\n%@", fileOut.exitCode, fileOut.combinedText]];
            if (![fileOut.stdoutText containsString:@"arm64"]) {
                status = PRWorstStatus(status, PRCheckStatusFail);
            }
            PRCommandOutput *lipoOut = PRRunCommand(@"/usr/bin/lipo", @[@"-archs", execPath]);
            [log addObject:[NSString stringWithFormat:@"$ lipo -archs (exit %d)\n%@", lipoOut.exitCode, lipoOut.combinedText]];
            PRCommandOutput *otoolOut = PRRunCommand(@"/usr/bin/otool", @[@"-L", execPath]);
            [log addObject:[NSString stringWithFormat:@"$ otool -L (exit %d)\n%@", otoolOut.exitCode, otoolOut.combinedText]];
        } else {
            status = PRWorstStatus(status, PRCheckStatusFail);
            [log addObject:@"ERROR: Executable path missing."];
        }

        if ([fm fileExistsAtPath:plistPath]) {
            PRCommandOutput *plutil = PRRunCommand(@"/usr/bin/plutil", @[@"-lint", plistPath]);
            [log addObject:[NSString stringWithFormat:@"$ plutil -lint Info.plist (exit %d)\n%@", plutil.exitCode, plutil.combinedText]];
            if (plutil.exitCode != 0) status = PRWorstStatus(status, PRCheckStatusFail);
        } else {
            status = PRWorstStatus(status, PRCheckStatusWarn);
            [log addObject:@"WARN: Info.plist not found (running outside .app bundle?)."];
        }

        BOOL hasIcon = [fm fileExistsAtPath:iconPath];
        BOOL hasEn = [fm fileExistsAtPath:enPath];
        BOOL hasTh = [fm fileExistsAtPath:thPath];
        [log addObject:[NSString stringWithFormat:@"AppIcon.icns: %@", hasIcon ? @"present" : @"missing"]];
        [log addObject:[NSString stringWithFormat:@"en-GB.lproj/Localizable.strings: %@", hasEn ? @"present" : @"missing"]];
        [log addObject:[NSString stringWithFormat:@"th.lproj/Localizable.strings: %@", hasTh ? @"present" : @"missing"]];
        if (!hasIcon || !hasEn || !hasTh) {
            status = PRWorstStatus(status, PRCheckStatusWarn);
        }

        detail = [NSString stringWithFormat:@"arm64=%@ · icon=%@ · en-GB=%@ · th=%@",
                  status == PRCheckStatusFail ? @"check" : @"ok",
                  hasIcon ? @"yes" : @"no",
                  hasEn ? @"yes" : @"no",
                  hasTh ? @"yes" : @"no"];
    } else if ([checkID isEqualToString:@"gatekeeper_signing"]) {
        NSString *selfBundle = [NSBundle mainBundle].bundlePath;
        NSArray<NSString *> *targets = PRDiscoverVerificationTargets(selfBundle, cleanExplicitPaths);

        if (targets.count == 0) {
            status = PRCheckStatusSkipped;
            detail = @"No .app bundle or target artifact available for codesign/pkgutil/spctl.";
            [log addObject:detail];
        } else {
            NSString *expectedTeamID = PRResolveExpectedTeamID();
            BOOL sawInstaller = NO;
            BOOL quarantineFailed = NO;
            BOOL quarantineSucceeded = NO;
            BOOL teamMismatch = NO;
            for (NSString *path in targets) {
                [log addObject:[NSString stringWithFormat:@"--- Target: %@ ---", path]];
                NSString *ext = path.pathExtension.lowercaseString;
                BOOL isInstaller = [ext isEqualToString:@"pkg"];
                BOOL isDmg = [ext isEqualToString:@"dmg"];
                BOOL isApp = [ext isEqualToString:@"app"];
                if (isInstaller) sawInstaller = YES;

                PRCommandOutput *pu = nil;
                if (isApp || isDmg) {
                    PRCommandOutput *cs = PRRunCommand(@"/usr/bin/codesign",
                                                       @[@"--verify", @"--deep", @"--strict", @"--verbose=2", path]);
                    [log addObject:[NSString stringWithFormat:@"$ codesign --verify (exit %d)\n%@", cs.exitCode, cs.combinedText]];
                    if (cs.exitCode != 0) {
                        status = PRWorstStatus(status, PRCheckStatusFail);
                    }
                } else if (isInstaller) {
                    pu = PRRunCommand(@"/usr/sbin/pkgutil",
                                      @[@"--check-signature", path]);
                    [log addObject:[NSString stringWithFormat:@"$ pkgutil --check-signature (exit %d)\n%@", pu.exitCode, pu.combinedText]];
                }

                NSArray<NSString *> *spctlArgs = nil;
                NSString *spctlDesc = nil;
                if (isInstaller) {
                    spctlArgs = @[@"--assess", @"--type", @"install", @"-vv", path];
                    spctlDesc = @"--type install";
                } else if (isDmg) {
                    spctlArgs = @[@"--assess", @"--type", @"open", @"--context", @"context:primary-signature", @"-vv", path];
                    spctlDesc = @"--type open --context context:primary-signature";
                } else {
                    spctlArgs = @[@"--assess", @"--type", @"execute", @"-vv", path];
                    spctlDesc = @"--type execute";
                }
                PRCommandOutput *sp = PRRunCommand(@"/usr/sbin/spctl", spctlArgs);
                [log addObject:[NSString stringWithFormat:@"$ spctl --assess %@ (exit %d)\n%@", spctlDesc, sp.exitCode, sp.combinedText]];

                int dittoExit = -1;
                int xattrExit = -1;
                int qspExit = -1;
                if (runQuarantineProbe && (isApp || isInstaller)) {
                    NSString *tmplStr = [NSTemporaryDirectory() stringByAppendingPathComponent:@"inix-quarantine-XXXXXX"];
                    char *tmpl = strdup(tmplStr.fileSystemRepresentation);
                    if (!tmpl) {
                        quarantineFailed = YES;
                        status = PRWorstStatus(status, PRCheckStatusWarn);
                        [log addObject:@"WARN: unable to allocate temporary directory template for quarantine probe."];
                    } else {
                        char *created = mkdtemp(tmpl);
                        if (!created) {
                            int savedErrno = errno;
                            quarantineFailed = YES;
                            status = PRWorstStatus(status, PRCheckStatusWarn);
                            [log addObject:[NSString stringWithFormat:@"WARN: mkdtemp failed for quarantine probe: %s", strerror(savedErrno)]];
                        } else {
                            NSString *tmpRoot = [[NSFileManager defaultManager] stringWithFileSystemRepresentation:created length:strlen(created)];
                            NSString *tmpCopy = [tmpRoot stringByAppendingPathComponent:path.lastPathComponent];
                            NSFileManager *fm = [NSFileManager defaultManager];
                            PRCommandOutput *ditto = PRRunCommand(@"/usr/bin/ditto", @[path, tmpCopy]);
                            dittoExit = ditto.exitCode;
                            [log addObject:[NSString stringWithFormat:@"$ ditto copy (exit %d)\n%@", ditto.exitCode, ditto.combinedText]];
                            if (ditto.exitCode != 0) {
                                quarantineFailed = YES;
                                status = PRWorstStatus(status, PRCheckStatusWarn);
                                [log addObject:@"WARN: quarantine probe aborted because ditto copy failed."];
                            } else {
                                NSString *qval = @"0081;658f0000;Safari;00000000-0000-0000-0000-000000000000";
                                PRCommandOutput *xa = PRRunCommand(@"/usr/bin/xattr",
                                                                   @[@"-w", @"com.apple.quarantine", qval, tmpCopy]);
                                xattrExit = xa.exitCode;
                                [log addObject:[NSString stringWithFormat:@"$ xattr -w com.apple.quarantine (exit %d)\n%@", xa.exitCode, xa.combinedText]];
                                if (xa.exitCode != 0) {
                                    quarantineFailed = YES;
                                    status = PRWorstStatus(status, PRCheckStatusWarn);
                                    [log addObject:@"WARN: quarantine probe aborted because xattr failed (refusing to assess unquarantined copy)."];
                                } else {
                                    NSString *qType = isInstaller ? @"install" : @"execute";
                                    PRCommandOutput *qsp = PRRunCommand(@"/usr/sbin/spctl",
                                                                        @[@"--assess", @"--type", qType, @"-vv", tmpCopy]);
                                    qspExit = qsp.exitCode;
                                    [log addObject:[NSString stringWithFormat:@"$ spctl quarantined copy --type %@ (exit %d)\n%@", qType, qsp.exitCode, qsp.combinedText]];
                                    if (qsp.exitCode == 0) {
                                        quarantineSucceeded = YES;
                                    } else {
                                        quarantineFailed = YES;
                                        status = PRWorstStatus(status, PRCheckStatusWarn);
                                    }
                                }
                            }
                            NSError *rmErr = nil;
                            if (![fm removeItemAtPath:tmpRoot error:&rmErr]) {
                                [log addObject:[NSString stringWithFormat:@"WARN: failed to remove quarantine temp dir: %@",
                                                rmErr.localizedDescription ?: @"unknown error"]];
                            }
                        }
                        free(tmpl);
                    }
                }

                if (isInstaller && pu != nil) {
                    PRPkgEvalResult ev = PRPkgEvaluateResult(pu.exitCode,
                                                             pu.combinedText.UTF8String ?: "",
                                                             expectedTeamID.UTF8String,
                                                             sp.exitCode,
                                                             runQuarantineProbe ? 1 : 0,
                                                             dittoExit,
                                                             xattrExit,
                                                             qspExit);
                    if (ev.needs_hardware && ev.status != PR_PKG_STATUS_FAIL) {
                        teamMismatch = YES;
                        status = PRWorstStatus(status, PRCheckStatusNeedsHardware);
                        [log addObject:[NSString stringWithFormat:@"NEEDS HARDWARE: pkgutil signature did not match expected Team ID (%@) for gk_mac_pkg_trust.",
                                        expectedTeamID.length > 0 ? expectedTeamID : @"unavailable"]];
                    } else {
                        status = PRWorstStatus(status, PRPkgStatusToCheckStatus(ev.status));
                    }
                } else if (sp.exitCode != 0) {
                    status = PRWorstStatus(status, PRCheckStatusWarn);
                }
            }
            // Melted-in-iron rule: Linux-implemented .pkg trust awaiting physical MacBook verification
            // reports yellow (Needs Hardware), never red (Fail / Dropped / Gap).
            if (!sawInstaller) {
                status = PRWorstStatus(status, PRCheckStatusNeedsHardware);
                [log addObject:@"NEEDS HARDWARE: No .pkg installer target found (gk_mac_pkg_trust awaiting signed .pkg verification on MacBook)."];
            }
            NSString *probeNote = @"";
            if (runQuarantineProbe) {
                if (quarantineFailed) {
                    probeNote = @" + quarantine probe failed (Warn)";
                } else if (quarantineSucceeded) {
                    probeNote = @" + quarantine probe";
                }
            }
            NSString *pkgNote = (!sawInstaller || teamMismatch) ? @" · .pkg Needs Hardware" : @"";
            detail = [NSString stringWithFormat:@"Checked %lu target(s) with codesign/pkgutil/spctl%@%@",
                      (unsigned long)targets.count,
                      probeNote,
                      pkgNote];
        }
    } else if ([checkID isEqualToString:@"gk_mac_pkg_trust"]) {
        NSString *selfBundle = [NSBundle mainBundle].bundlePath;
        NSArray<NSString *> *targets = PRDiscoverVerificationTargets(selfBundle, cleanExplicitPaths);
        NSMutableArray<NSString *> *pkgTargets = [NSMutableArray array];
        for (NSString *t in targets) {
            if (PRPkgHasExtension(t.lastPathComponent.UTF8String, "pkg")) {
                [pkgTargets addObject:t];
            }
        }
        if (pkgTargets.count == 0) {
            status = PRCheckStatusNeedsHardware;
            detail = @"No .pkg installer target provided; awaiting signed .pkg verification on Apple Silicon Mac.";
            [log addObject:detail];
            checkMeta = @{ @"pkgCount": @0, @"needsHardware": @YES };
        } else {
            NSString *expectedTeamID = PRResolveExpectedTeamID();
            BOOL anyNeedsHw = NO;
            NSMutableArray<NSDictionary<NSString *, id> *> *pkgEntries = [NSMutableArray array];
            for (NSString *pkgPath in pkgTargets) {
                [log addObject:[NSString stringWithFormat:@"--- Installer: %@ ---", pkgPath]];
                PRCommandOutput *pu = PRRunCommand(@"/usr/sbin/pkgutil", @[@"--check-signature", pkgPath]);
                [log addObject:[NSString stringWithFormat:@"$ pkgutil --check-signature (exit %d)\n%@", pu.exitCode, pu.combinedText]];
                PRCommandOutput *sp = PRRunCommand(@"/usr/sbin/spctl", @[@"--assess", @"--type", @"install", @"-vv", pkgPath]);
                [log addObject:[NSString stringWithFormat:@"$ spctl --assess --type install (exit %d)\n%@", sp.exitCode, sp.combinedText]];
                PRPkgEvalResult ev = PRPkgEvaluateResult(pu.exitCode,
                                                         pu.combinedText.UTF8String ?: "",
                                                         expectedTeamID.UTF8String,
                                                         sp.exitCode,
                                                         0, -1, -1, -1);
                if (ev.needs_hardware) {
                    anyNeedsHw = YES;
                    status = PRWorstStatus(status, PRCheckStatusNeedsHardware);
                } else {
                    status = PRWorstStatus(status, PRPkgStatusToCheckStatus(ev.status));
                }
                NSString *pkgSha = PRSHA256HexForPath(pkgPath);
                if (pkgSha.length > 0 && checkSHA256 == nil) {
                    checkSHA256 = pkgSha;
                }
                [pkgEntries addObject:@{
                    @"name": pkgPath.lastPathComponent ?: @"installer.pkg",
                    @"pkgutilExit": @(pu.exitCode),
                    @"spctlExit": @(sp.exitCode),
                    @"teamIdMatched": @(ev.team_id_ok ? YES : NO),
                    @"needsHardware": @(ev.needs_hardware ? YES : NO),
                    @"sha256": pkgSha ?: [NSNull null],
                }];
            }
            detail = anyNeedsHw
                ? [NSString stringWithFormat:@"Checked %lu .pkg installer(s); Team ID pinning requires signed release verification.", (unsigned long)pkgTargets.count]
                : [NSString stringWithFormat:@"Verified %lu .pkg installer(s) with pkgutil and spctl.", (unsigned long)pkgTargets.count];
            checkMeta = @{ @"pkgCount": @(pkgTargets.count), @"installers": pkgEntries };
        }
    } else if ([checkID isEqualToString:@"gk_mac_offline"]) {
        NSString *selfBundle = [NSBundle mainBundle].bundlePath;
        NSMutableArray<NSString *> *offlineTargets = [NSMutableArray array];
        if (cleanExplicitPaths.count > 0) {
            if ([selfBundle hasSuffix:@".app"]) {
                [offlineTargets addObject:selfBundle];
            }
            for (NSString *p in cleanExplicitPaths) {
                if (p.length > 0 && ![offlineTargets containsObject:p]) {
                    [offlineTargets addObject:p];
                }
            }
        } else if ([selfBundle hasSuffix:@".app"]) {
            [offlineTargets addObject:selfBundle];
        }

        if (offlineTargets.count == 0) {
            status = PRCheckStatusNeedsHardware;
            detail = @"No .app, .dmg, or .pkg target provided for offline stapled ticket validation.";
            [log addObject:detail];
            checkMeta = @{ @"hasStapledTicket": @NO, @"spctlOk": @NO, @"offlinePass": @NO, @"needsHardware": @YES, @"targetCount": @0 };
        } else {
            BOOL anyOfflinePass = NO;
            BOOL anyNeedsHw = NO;
            BOOL anyTimedOut = NO;
            BOOL allStaplerAvailable = YES;
            NSMutableArray<NSDictionary<NSString *, id> *> *targetEntries = [NSMutableArray array];
            uint64_t tBatchStart = PRMonotonicNowTicks();

            for (NSString *candidate in offlineTargets) {
                BOOL isExplicit = [cleanExplicitPaths containsObject:candidate];
                PRLogicOfflineTargetKind kind = PRLogicClassifyOfflineTarget(candidate ? candidate.UTF8String : NULL);
                const char *spctlTypeC = PRLogicSpctlTypeForOfflineTarget(kind);
                [log addObject:[NSString stringWithFormat:@"--- Offline Target: %@ ---", candidate]];

                if (kind == PR_OFFLINE_TARGET_NONE || !spctlTypeC) {
                    status = PRWorstStatus(status, PRCheckStatusNeedsHardware);
                    anyNeedsHw = YES;
                    [log addObject:[NSString stringWithFormat:@"Skipped unsupported offline target kind: %@", candidate.lastPathComponent]];
                    [targetEntries addObject:@{
                        @"target": candidate.lastPathComponent ?: @"",
                        @"targetKind": @"unsupported",
                        @"offlinePass": @NO,
                        @"needsHardware": @YES,
                    }];
                    continue;
                }

                NSString *spctlType = [NSString stringWithUTF8String:spctlTypeC];
                uint64_t tStart = PRMonotonicNowTicks();

                // 1. Local ticket inspection (zero network; checks s8ch magic per inix-698).
                NSString *localReason = nil;
                BOOL localTicketFound = PRInspectLocalStapledTicket(candidate, kind, &localReason);
                [log addObject:[NSString stringWithFormat:@"Local ticket check: %@ (%@)",
                                localTicketFound ? @"present" : @"absent", localReason ?: @""]];

                // 2. Check whether `xcrun --find stapler` exists before invoking it (fallback to resolved DEVELOPER_DIR).
                NSDictionary<NSString *, NSString *> *staplerEnv = nil;
                PRCommandOutput *staplerFind = PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"--find", @"stapler"], 10.0, nil);
                BOOL staplerToolMissing = (staplerFind.failedToLaunch || staplerFind.timedOut ||
                                           staplerFind.exitCode != 0 || staplerFind.stdoutText.length == 0);
                if (staplerToolMissing) {
                    NSDictionary<NSString *, NSString *> *xcodeEnv = PRXcodeDeveloperDirEnv();
                    if (xcodeEnv.count > 0) {
                        PRCommandOutput *fallbackFind = PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"--find", @"stapler"], 10.0, xcodeEnv);
                        if (!fallbackFind.failedToLaunch && !fallbackFind.timedOut &&
                            fallbackFind.exitCode == 0 && fallbackFind.stdoutText.length > 0) {
                            staplerFind = fallbackFind;
                            staplerEnv = xcodeEnv;
                            staplerToolMissing = NO;
                            [log addObject:[NSString stringWithFormat:@"xcrun --find stapler resolved via DEVELOPER_DIR=%@", xcodeEnv[@"DEVELOPER_DIR"]]];
                        }
                    }
                }
                if (staplerToolMissing) allStaplerAvailable = NO;

                PRCommandOutput *stapler = nil;
                if (staplerToolMissing) {
                    [log addObject:@"xcrun --find stapler: unavailable (Xcode/CLT required for online CloudKit check)."];
                } else {
                    stapler = PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"stapler", @"validate", @"-v", candidate], 30.0, staplerEnv);
                    [log addObject:[NSString stringWithFormat:@"$ xcrun stapler validate -v %@ (exit %d)\n%@",
                                    candidate.lastPathComponent, stapler.exitCode, stapler.combinedText]];
                    if (stapler.exitCode == PR_STAPLER_OFFLINE_EXIT_CODE) {
                        [log addObject:@"NOTE: stapler exited 68 (CloudKit unreachable offline per inix-698); relying on local ticket + spctl + launch probe."];
                    }
                }

                // 3. Gatekeeper assessment.
                NSArray<NSString *> *spctlArgs = (kind == PR_OFFLINE_TARGET_DMG)
                    ? @[@"--assess", @"--type", spctlType, @"--context", @"context:primary-signature", @"-vv", candidate]
                    : @[@"--assess", @"--type", spctlType, @"-vv", candidate];
                PRCommandOutput *spctl = PRRunCommandWithTimeout(@"/usr/sbin/spctl", spctlArgs, 30.0);
                [log addObject:[NSString stringWithFormat:@"$ spctl --assess --type %@ -vv %@ (exit %d)\n%@",
                                spctlType, candidate.lastPathComponent, spctl.exitCode, spctl.combinedText]];

                // 4. Isolated launch/signature probe (no GUI popup risk).
                BOOL launchProbeOk = NO;
                if (kind == PR_OFFLINE_TARGET_APP) {
                    PRCommandOutput *cs = PRRunCommandWithTimeout(@"/usr/bin/codesign",
                                                                  @[@"--verify", @"--deep", @"--strict", candidate], 15.0);
                    [log addObject:[NSString stringWithFormat:@"$ codesign --verify (offline probe, exit %d)\n%@",
                                    cs.exitCode, cs.combinedText]];
                    launchProbeOk = (!cs.failedToLaunch && !cs.timedOut && cs.exitCode == 0);
                } else if (kind == PR_OFFLINE_TARGET_PKG) {
                    PRCommandOutput *pu = PRRunCommandWithTimeout(@"/usr/sbin/pkgutil",
                                                                  @[@"--check-signature", candidate], 15.0);
                    [log addObject:[NSString stringWithFormat:@"$ pkgutil --check-signature (offline probe, exit %d)\n%@",
                                    pu.exitCode, pu.combinedText]];
                    launchProbeOk = (!pu.failedToLaunch && !pu.timedOut && pu.exitCode == 0);
                } else {
                    PRCommandOutput *cs = PRRunCommandWithTimeout(@"/usr/bin/codesign",
                                                                  @[@"--verify", @"--strict", candidate], 15.0);
                    [log addObject:[NSString stringWithFormat:@"$ codesign --verify .dmg (offline probe, exit %d)\n%@",
                                    cs.exitCode, cs.combinedText]];
                    launchProbeOk = (!cs.failedToLaunch && !cs.timedOut && cs.exitCode == 0);
                }

                double elapsedMs = PRMonotonicElapsedMs(tStart);
                int timedOut = ((stapler && stapler.timedOut) || spctl.timedOut) ? 1 : 0;
                int staplerExit = stapler ? stapler.exitCode : -1;
                const char *staplerOutC = (stapler && stapler.combinedText) ? stapler.combinedText.UTF8String : "";

                PRLogicOfflineEvalResult ev = PRLogicEvaluateOfflineTicket(1,
                                                                           isExplicit ? 1 : 0,
                                                                           staplerToolMissing ? 1 : 0,
                                                                           timedOut,
                                                                           localTicketFound ? 1 : 0,
                                                                           staplerExit,
                                                                           staplerOutC,
                                                                           spctl.exitCode,
                                                                           launchProbeOk ? 1 : 0);
                status = PRWorstStatus(status, PRLogicCodeToCheckStatus(ev.code));
                if (ev.offline_pass) anyOfflinePass = YES;
                if (ev.needs_hardware) anyNeedsHw = YES;
                if (timedOut) anyTimedOut = YES;

                [targetEntries addObject:@{
                    @"target": candidate.lastPathComponent ?: @"",
                    @"targetKind": spctlType,
                    @"isExplicitTarget": @(isExplicit),
                    @"localTicketFound": @(localTicketFound),
                    @"staplerToolAvailable": @(!staplerToolMissing),
                    @"staplerOfflineExit68": @(ev.stapler_offline ? YES : NO),
                    @"hasStapledTicket": @(ev.has_stapled_ticket ? YES : NO),
                    @"spctlOk": @(ev.spctl_ok ? YES : NO),
                    @"launchProbeOk": @(launchProbeOk),
                    @"offlinePass": @(ev.offline_pass ? YES : NO),
                    @"staplerExit": @(staplerExit),
                    @"spctlExit": @(spctl.exitCode),
                    @"duration_ms": @(elapsedMs),
                }];
            }

            double totalMs = PRMonotonicElapsedMs(tBatchStart);
            if (offlineTargets.count == 1) {
                NSDictionary *first = targetEntries.firstObject ?: @{};
                if ([first[@"offlinePass"] boolValue]) {
                    detail = [first[@"staplerOfflineExit68"] boolValue]
                        ? [NSString stringWithFormat:@"Local stapled ticket, spctl (%@), and offline probe passed for %@ (CloudKit offline, exit 68).",
                           first[@"targetKind"], first[@"target"]]
                        : [NSString stringWithFormat:@"Stapled ticket, spctl (%@), and offline probe passed for %@.",
                           first[@"targetKind"], first[@"target"]];
                } else if (anyNeedsHw) {
                    detail = !allStaplerAvailable
                        ? @"Xcode stapler tool unavailable and no verified offline ticket found; Needs Hardware."
                        : @"No valid offline stapled ticket present on this target; notarised release required on Mac.";
                } else if (anyTimedOut) {
                    detail = @"Offline stapler/spctl validation timed out.";
                } else {
                    detail = [NSString stringWithFormat:@"Offline ticket validation failed for %@.", first[@"target"]];
                }
                NSMutableDictionary *meta = [first mutableCopy];
                meta[@"targetCount"] = @(offlineTargets.count);
                meta[@"targets"] = targetEntries;
                checkMeta = meta;
            } else {
                detail = [NSString stringWithFormat:@"Checked %lu target(s) for offline stapled tickets (anyPass=%@, needsHardware=%@).",
                          (unsigned long)offlineTargets.count,
                          anyOfflinePass ? @"yes" : @"no",
                          anyNeedsHw ? @"yes" : @"no"];
                checkMeta = @{
                    @"targetCount": @(offlineTargets.count),
                    @"targets": targetEntries,
                    @"offlinePass": @(status == PRCheckStatusPass),
                    @"needsHardware": @(anyNeedsHw),
                    @"staplerToolAvailable": @(allStaplerAvailable),
                    @"duration_ms": @(totalMs),
                };
            }
        }
    } else if ([checkID isEqualToString:@"xcode_resource_oracles"]) {
        NSArray<NSString *> *tools = @[@"scntool", @"ibtool", @"actool", @"momc", @"metal", @"coremlc"];
        NSDictionary<NSString *, id> *manifest = PRLoadBundledOracleManifest();
        NSString *fixturesRoot = [[NSBundle mainBundle].resourcePath stringByAppendingPathComponent:@"fixtures"];
        NSFileManager *fm = [NSFileManager defaultManager];

        NSString *tmplStr = [NSTemporaryDirectory() stringByAppendingPathComponent:@"inix-oracles-XXXXXX"];
        char *tmpl = strdup(tmplStr.fileSystemRepresentation);
        NSString *workDir = nil;
        if (tmpl && mkdtemp(tmpl) != NULL) {
            workDir = [fm stringWithFileSystemRepresentation:tmpl length:strlen(tmpl)];
        }
        if (tmpl) free(tmpl);

        NSMutableArray<NSDictionary<NSString *, id> *> *oracleResults = [NSMutableArray array];
        int toolCodes[PR_XCODE_ORACLE_TOOL_COUNT];
        for (NSUInteger i = 0; i < PR_XCODE_ORACLE_TOOL_COUNT; i++) {
            toolCodes[i] = PR_LOGIC_CODE_NEEDS_HARDWARE;
        }
        NSMutableString *digestAccumulator = [NSMutableString string];

        NSDictionary<NSString *, NSString *> *xcodeEnv = PRXcodeDeveloperDirEnv();
        NSString *hostXcodeRaw = PRXcodeVersionString();
        NSString *hostXcodeKey = nil;
        NSRegularExpression *xcodeRe = [NSRegularExpression regularExpressionWithPattern:@"Xcode\\s+(\\d+(?:\\.\\d+)?)"
                                                                               options:0
                                                                                 error:nil];
        if (xcodeRe && hostXcodeRaw.length > 0) {
            NSTextCheckingResult *m = [xcodeRe firstMatchInString:hostXcodeRaw options:0 range:NSMakeRange(0, hostXcodeRaw.length)];
            if (m && m.numberOfRanges > 1) {
                hostXcodeKey = [hostXcodeRaw substringWithRange:[m rangeAtIndex:1]];
            }
        }

        for (NSUInteger idx = 0; idx < tools.count; idx++) {
            NSString *tool = tools[idx];
            NSDictionary *entry = [manifest[tool] isKindOfClass:[NSDictionary class]] ? manifest[tool] : nil;
            NSDictionary *byXcode = [entry[@"expected_sha256_by_xcode"] isKindOfClass:[NSDictionary class]]
                ? entry[@"expected_sha256_by_xcode"] : nil;
            NSString *expectedSha = nil;
            BOOL missingXcodeMapping = NO;
            if (byXcode.count > 0) {
                if (hostXcodeKey.length > 0) {
                    for (NSString *k in byXcode) {
                        if ([byXcode[k] isKindOfClass:[NSString class]] &&
                            PRLogicXcodeVersionMatchesKey(hostXcodeKey.UTF8String, k.UTF8String)) {
                            expectedSha = byXcode[k];
                            break;
                        }
                    }
                }
                if (expectedSha.length == 0) {
                    missingXcodeMapping = YES;
                }
            } else {
                expectedSha = [entry[@"expected_sha256"] isKindOfClass:[NSString class]] ? entry[@"expected_sha256"] : nil;
            }

            PRCommandOutput *finder = PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"--find", tool], 10.0, xcodeEnv);
            if (finder.failedToLaunch || finder.timedOut || finder.exitCode != 0 || finder.stdoutText.length == 0 || !workDir) {
                toolCodes[idx] = PR_LOGIC_CODE_NEEDS_HARDWARE;
                char jbuf[512];
                if (PRLogicFormatOracleToolJSON(jbuf, sizeof(jbuf), tool.UTF8String, "needs_hardware", finder.exitCode, 0.0, NULL)) {
                    [log addObject:[NSString stringWithFormat:@"%s (Xcode command-line tools required)", jbuf]];
                } else {
                    [log addObject:[NSString stringWithFormat:@"[%@] Needs Hardware: Xcode command-line tools required for byte-oracle comparison.", tool]];
                }
                [oracleResults addObject:@{
                    @"tool": tool,
                    @"status": @"needs_hardware",
                    @"exitCode": @(finder.exitCode),
                    @"duration_ms": @0.0,
                    @"sha256": [NSNull null],
                    @"expected_sha256": expectedSha ?: [NSNull null],
                    @"digestMatched": @NO,
                    @"note": @"Xcode command-line tools required for byte-oracle comparison",
                }];
                continue;
            }

            NSError *fixErr = nil;
            NSString *outRel = nil;
            NSArray<NSString *> *secondArgs = nil;
            NSArray<NSString *> *args = nil;
            NSString *mode = @"compile";

            // Use relative paths with workingDirectory = workDir so temp dir paths never leak into digests.
            if ([tool isEqualToString:@"scntool"]) {
                NSString *inRel = @"fixture.dae";
                outRel = @"fixture.scn";
                NSString *dae = @"<?xml version=\"1.0\" encoding=\"utf-8\"?>"
                                 @"<COLLADA xmlns=\"http://www.collada.org/2005/11/COLLADASchema\" version=\"1.4.1\">"
                                 @"<asset><up_axis>Y_UP</up_axis></asset>"
                                 @"<library_visual_scenes><visual_scene id=\"Scene\" name=\"Scene\"/></library_visual_scenes>"
                                 @"<scene><instance_visual_scene url=\"#Scene\"/></scene></COLLADA>\n";
                PRWriteTextFile([workDir stringByAppendingPathComponent:inRel], dae, &fixErr);
                args = @[@"scntool", @"--convert", inRel, @"--format", @"scn", @"--output", outRel];
            } else if ([tool isEqualToString:@"ibtool"]) {
                NSString *inRel = @"MainMenu.xib";
                outRel = @"MainMenu.nib";
                NSString *bundled = fixturesRoot ? [fixturesRoot stringByAppendingPathComponent:@"MainMenu.xib"] : nil;
                NSString *dest = [workDir stringByAppendingPathComponent:inRel];
                [fm removeItemAtPath:dest error:nil];
                if (bundled && [fm fileExistsAtPath:bundled]) {
                    [fm copyItemAtPath:bundled toPath:dest error:&fixErr];
                } else {
                    fixErr = [NSError errorWithDomain:@"dev.inix.parity-runner" code:2 userInfo:@{NSLocalizedDescriptionKey: @"Bundled MainMenu.xib missing"}];
                }
                args = @[@"ibtool", @"--compile", outRel, inRel];
            } else if ([tool isEqualToString:@"actool"]) {
                NSString *inRel = @"Fixture.xcassets";
                outRel = @"actool-out";
                NSString *plistOut = @"assetcatalog-info.plist";
                NSString *inFull = [workDir stringByAppendingPathComponent:inRel];
                [fm createDirectoryAtPath:[workDir stringByAppendingPathComponent:outRel] withIntermediateDirectories:YES attributes:nil error:nil];
                PRWriteTextFile([inFull stringByAppendingPathComponent:@"Contents.json"],
                                @"{\"info\":{\"author\":\"xcode\",\"version\":1}}\n", &fixErr);
                PRWriteTextFile([inFull stringByAppendingPathComponent:@"Colors.colorset/Contents.json"],
                                @"{\"colors\":[{\"idiom\":\"universal\",\"color\":{\"color-space\":\"srgb\",\"components\":{\"alpha\":\"1.0\",\"blue\":\"0.5\",\"green\":\"0.5\",\"red\":\"0.5\"}}}],\"info\":{\"author\":\"xcode\",\"version\":1}}\n",
                                &fixErr);
                args = @[@"actool", @"--compile", outRel, @"--platform", @"macosx",
                         @"--minimum-deployment-target", @"14.0",
                         @"--output-partial-info-plist", plistOut, inRel];
            } else if ([tool isEqualToString:@"momc"]) {
                NSString *inRel = @"Fixture.xcdatamodeld";
                outRel = @"Fixture.momd";
                NSString *bundled = fixturesRoot ? [fixturesRoot stringByAppendingPathComponent:@"Fixture.xcdatamodeld"] : nil;
                NSString *dest = [workDir stringByAppendingPathComponent:inRel];
                [fm removeItemAtPath:dest error:nil];
                if (bundled && [fm fileExistsAtPath:bundled]) {
                    [fm copyItemAtPath:bundled toPath:dest error:&fixErr];
                } else {
                    fixErr = [NSError errorWithDomain:@"dev.inix.parity-runner" code:2 userInfo:@{NSLocalizedDescriptionKey: @"Bundled Fixture.xcdatamodeld missing"}];
                }
                args = @[@"momc", inRel, outRel];
            } else if ([tool isEqualToString:@"metal"]) {
                NSString *inRel = @"Shader.metal";
                NSString *airRel = @"shader.air";
                outRel = @"Shader.metallib";
                NSString *bundled = fixturesRoot ? [fixturesRoot stringByAppendingPathComponent:@"Shader.metal"] : nil;
                NSString *dest = [workDir stringByAppendingPathComponent:inRel];
                [fm removeItemAtPath:dest error:nil];
                if (bundled && [fm fileExistsAtPath:bundled]) {
                    [fm copyItemAtPath:bundled toPath:dest error:&fixErr];
                } else {
                    fixErr = [NSError errorWithDomain:@"dev.inix.parity-runner" code:2 userInfo:@{NSLocalizedDescriptionKey: @"Bundled Shader.metal missing"}];
                }
                args = @[@"-sdk", @"macosx", @"metal", @"-c", inRel, @"-o", airRel];
                secondArgs = @[@"-sdk", @"macosx", @"metallib", airRel, @"-o", outRel];
            } else {
                // coremlc: ALWAYS compile bundled Tiny.mlmodel (never stub with --version).
                NSString *inRel = @"Tiny.mlmodel";
                outRel = @"coreml-out";
                NSString *bundled = fixturesRoot ? [fixturesRoot stringByAppendingPathComponent:@"Tiny.mlmodel"] : nil;
                NSString *dest = [workDir stringByAppendingPathComponent:inRel];
                [fm removeItemAtPath:dest error:nil];
                [fm createDirectoryAtPath:[workDir stringByAppendingPathComponent:outRel] withIntermediateDirectories:YES attributes:nil error:nil];
                if (bundled && [fm fileExistsAtPath:bundled]) {
                    [fm copyItemAtPath:bundled toPath:dest error:&fixErr];
                } else {
                    fixErr = [NSError errorWithDomain:@"dev.inix.parity-runner" code:2 userInfo:@{NSLocalizedDescriptionKey: @"Bundled Tiny.mlmodel missing"}];
                }
                args = @[@"coremlc", @"compile", inRel, outRel];
            }

            if (fixErr) {
                toolCodes[idx] = PR_LOGIC_CODE_FAIL;
                [log addObject:[NSString stringWithFormat:@"[%@] Failed to prepare fixture: %@", tool, fixErr.localizedDescription ?: @"unknown"]];
                [oracleResults addObject:@{
                    @"tool": tool,
                    @"status": @"fail",
                    @"exitCode": @(-1),
                    @"duration_ms": @0.0,
                    @"sha256": [NSNull null],
                    @"expected_sha256": expectedSha ?: [NSNull null],
                    @"digestMatched": @NO,
                    @"mode": mode,
                }];
                continue;
            }

            uint64_t tStart = PRMonotonicNowTicks();
            PRCommandOutput *run = PRRunCommandWithTimeoutInDirAndEnv(@"/usr/bin/xcrun", args, workDir, PR_XCODE_ORACLE_TIMEOUT_SECONDS, xcodeEnv);
            if (secondArgs && !run.failedToLaunch && !run.timedOut && run.exitCode == 0) {
                run = PRRunCommandWithTimeoutInDirAndEnv(@"/usr/bin/xcrun", secondArgs, workDir, PR_XCODE_ORACLE_TIMEOUT_SECONDS, xcodeEnv);
            }
            double elapsedMs = PRMonotonicElapsedMs(tStart);
            // N3 / R2-N1 / Wave 4H (F1): for every tool with a positive Linux reference timing in the
            // bundled manifest (coremlc, momc, ibtool, and any future timed tool), run 3 warm runs after
            // the initial run (warm-up) and record their median so cold xcrun startup does not skew parity ratios.
            // Never fall back to the cold first run for perf_baseline when the first run is >= 5000 ms or any warm run fails.
            BOOL isRefTimedTool = NO;
            if (entry) {
                id rawRefMs = entry[@"linux_reference_ms"];
                if ([rawRefMs isKindOfClass:[NSNumber class]] && ((NSNumber *)rawRefMs).doubleValue > 0.0) {
                    isRefTimedTool = YES;
                }
                id rawRefByXcode = entry[@"linux_reference_ms_by_xcode"];
                if (!isRefTimedTool && [rawRefByXcode isKindOfClass:[NSDictionary class]]) {
                    for (id v in ((NSDictionary *)rawRefByXcode).allValues) {
                        if ([v isKindOfClass:[NSNumber class]] && ((NSNumber *)v).doubleValue > 0.0) {
                            isRefTimedTool = YES;
                            break;
                        }
                    }
                }
            }
            BOOL warmMedianAvailable = NO;
            NSString *timingNote = nil;
            if (isRefTimedTool) {
                if (run.failedToLaunch || run.timedOut || run.exitCode != 0) {
                    timingNote = @"warm median unavailable: initial run failed or timed out";
                } else if (elapsedMs >= 5000.0) {
                    timingNote = [NSString stringWithFormat:@"warm median unavailable: initial run %.3f ms >= 5000 ms threshold (not used for perf_baseline)", elapsedMs];
                } else {
                    NSMutableArray<NSNumber *> *warmSamples = [NSMutableArray arrayWithCapacity:3];
                    BOOL allWarmOK = YES;
                    for (int w = 0; w < 3; w++) {
                        uint64_t wtStart = PRMonotonicNowTicks();
                        PRCommandOutput *wRun = PRRunCommandWithTimeoutInDirAndEnv(@"/usr/bin/xcrun", args, workDir, PR_XCODE_ORACLE_TIMEOUT_SECONDS, xcodeEnv);
                        if (secondArgs && !wRun.failedToLaunch && !wRun.timedOut && wRun.exitCode == 0) {
                            wRun = PRRunCommandWithTimeoutInDirAndEnv(@"/usr/bin/xcrun", secondArgs, workDir, PR_XCODE_ORACLE_TIMEOUT_SECONDS, xcodeEnv);
                        }
                        double wMs = PRMonotonicElapsedMs(wtStart);
                        if (wRun.failedToLaunch || wRun.timedOut || wRun.exitCode != 0) {
                            allWarmOK = NO;
                            timingNote = [NSString stringWithFormat:@"warm median unavailable: warm run %d failed or timed out (cold run not used for perf_baseline)", w + 1];
                            break;
                        }
                        [warmSamples addObject:@(PRLogicSanitizeDurationMs(wMs))];
                    }
                    if (allWarmOK && warmSamples.count == 3) {
                        [warmSamples sortUsingSelector:@selector(compare:)];
                        elapsedMs = warmSamples[1].doubleValue;
                        warmMedianAvailable = YES;
                        timingNote = [NSString stringWithFormat:@"warm median of 3 runs (1 warm-up): %.3f ms [%.3f, %.3f, %.3f]",
                                      elapsedMs,
                                      warmSamples[0].doubleValue,
                                      warmSamples[1].doubleValue,
                                      warmSamples[2].doubleValue];
                    }
                }
            }
            NSString *shaHex = nil;
            if (run.exitCode == 0 && outRel) {
                NSString *outFull = [workDir stringByAppendingPathComponent:outRel];
                if ([tool isEqualToString:@"coremlc"]) {
                    // coremlc compile creates Tiny.mlmodelc inside coreml-out.
                    NSString *nested = [outFull stringByAppendingPathComponent:@"Tiny.mlmodelc"];
                    if ([fm fileExistsAtPath:nested]) {
                        outFull = nested;
                    }
                }
                shaHex = PRSHA256HexForPath(outFull);
            }

            PRLogicXcodeToolEval ev;
            if (missingXcodeMapping) {
                ev.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
                ev.needs_hardware = 1;
                ev.ok = 0;
                ev.digest_matched = 0;
                ev.digest_mismatch = 0;
                ev.duration_ms = PRLogicSanitizeDurationMs(elapsedMs);
                [log addObject:[NSString stringWithFormat:@"[%@] Needs Hardware: no reference digest mapped for host Xcode version '%@'.",
                                tool, hostXcodeKey ?: @"unknown"]];
            } else {
                ev = PRLogicEvaluateXcodeTool(tool.UTF8String,
                                              1,
                                              run.failedToLaunch ? 1 : 0,
                                              run.timedOut ? 1 : 0,
                                              run.exitCode,
                                              run.stderrText.UTF8String ?: "",
                                              shaHex.UTF8String,
                                              expectedSha.UTF8String,
                                              elapsedMs);
            }
            if (timingNote) {
                [log addObject:[NSString stringWithFormat:@"[%@] %@", tool, timingNote]];
            }
            toolCodes[idx] = ev.code;
            NSString *statusKey = [NSString stringWithUTF8String:PRLogicCodeToStatusKey(ev.code)];
            if (shaHex.length > 0) {
                [digestAccumulator appendFormat:@"%@=%@\n", tool, shaHex];
            }
            char jbuf[512];
            if (PRLogicFormatOracleToolJSON(jbuf, sizeof(jbuf), tool.UTF8String, statusKey.UTF8String, run.exitCode, ev.duration_ms, shaHex.UTF8String)) {
                [log addObject:[NSString stringWithFormat:@"%s (expected=%@)\n%@",
                                jbuf, expectedSha ?: @"none", run.combinedText]];
            } else {
                [log addObject:[NSString stringWithFormat:@"[%@] %@ (exit=%d, %.1f ms, sha256=%@, expected=%@)\n%@",
                                tool, statusKey, run.exitCode, ev.duration_ms,
                                shaHex ?: @"none", expectedSha ?: @"none", run.combinedText]];
            }
            [oracleResults addObject:@{
                @"tool": tool,
                @"status": statusKey,
                @"mode": mode,
                @"exitCode": @(run.exitCode),
                @"duration_ms": @(ev.duration_ms),
                @"warmMedianAvailable": @(isRefTimedTool ? warmMedianAvailable : YES),
                @"sha256": (shaHex.length > 0) ? shaHex : [NSNull null],
                @"expected_sha256": expectedSha ?: [NSNull null],
                @"digestMatched": @(ev.digest_matched ? YES : NO),
                @"digestMismatch": @(ev.digest_mismatch ? YES : NO),
            }];
        }

        if (workDir) {
            [fm removeItemAtPath:workDir error:nil];
        }

        size_t nPass = 0, nNeedsHw = 0, nPartial = 0, nWarn = 0, nFail = 0;
        int agg = PRLogicAggregateOracleStatuses(toolCodes, tools.count, &nPass, &nNeedsHw, &nPartial, &nWarn, &nFail);
        status = PRLogicCodeToCheckStatus(agg);
        if (digestAccumulator.length > 0) {
            checkSHA256 = PRSHA256HexForData([digestAccumulator dataUsingEncoding:NSUTF8StringEncoding]);
        }
        if (nNeedsHw == tools.count) {
            detail = @"Xcode command-line tools required for byte-oracle comparison.";
        } else {
            detail = [NSString stringWithFormat:@"%lu/%lu verified · %lu partial · %lu needs hardware · %lu warn · %lu failed",
                      (unsigned long)nPass, (unsigned long)tools.count,
                      (unsigned long)nPartial, (unsigned long)nNeedsHw, (unsigned long)nWarn, (unsigned long)nFail];
        }
        checkMeta = @{ @"oracles": oracleResults };
    } else if ([checkID isEqualToString:@"perf_baseline"]) {
        NSDictionary<NSString *, id> *hostMeta = [PRRunner collectHostMetadata];
        BOOL isAppleSilicon = [hostMeta[@"isAppleSilicon"] boolValue];
        NSString *chip = hostMeta[@"chipModel"] ?: @"";
        NSString *osVer = hostMeta[@"osVersion"] ?: @"";
        NSString *xcodeVer = hostMeta[@"xcodeVersion"] ?: @"unavailable";
        NSString *arch = hostMeta[@"arch"] ?: @"unknown";

        // Extract host Xcode major.minor key for matching linux_reference_ms_by_xcode.
        NSString *hostXcodeKey = nil;
        NSRegularExpression *xcodeRe = [NSRegularExpression regularExpressionWithPattern:@"Xcode\\s+(\\d+(?:\\.\\d+)?)"
                                                                               options:0
                                                                                 error:nil];
        if (xcodeRe && xcodeVer.length > 0) {
            NSTextCheckingResult *m = [xcodeRe firstMatchInString:xcodeVer options:0 range:NSMakeRange(0, xcodeVer.length)];
            if (m && m.numberOfRanges > 1) {
                hostXcodeKey = [xcodeVer substringWithRange:[m rangeAtIndex:1]];
            }
        }

        // Compare every expected workload individually against bundled Linux reference timings.
        // Every expected tool must be measured and achieve mac_ms / linux_ref_ms >= 1.0.
        NSDictionary<NSString *, id> *manifest = PRLoadBundledOracleManifest();
        NSArray *oracleResults = [windowInfo[@"oracleResults"] isKindOfClass:[NSArray class]]
            ? (NSArray *)windowInfo[@"oracleResults"] : nil;
        NSMutableDictionary<NSString *, NSDictionary *> *rowByTool = [NSMutableDictionary dictionary];
        for (id obj in oracleResults) {
            if (![obj isKindOfClass:[NSDictionary class]]) continue;
            NSDictionary *row = (NSDictionary *)obj;
            NSString *tool = [row[@"tool"] isKindOfClass:[NSString class]] ? (NSString *)row[@"tool"] : nil;
            if (tool.length > 0) {
                rowByTool[tool] = row;
            }
        }

        NSArray<NSString *> *sortedManifestTools = [[manifest allKeys] sortedArrayUsingSelector:@selector(compare:)];
        NSMutableArray<NSDictionary<NSString *, id> *> *comparisons = [NSMutableArray array];
        NSMutableArray<NSString *> *missingTools = [NSMutableArray array];
        NSMutableArray<NSString *> *unmappedTools = [NSMutableArray array];
        int expectedTools = 0;
        int comparedTools = 0;
        int toolsBelowParity = 0;
        double minRatio = 0.0;
        double totalMacMs = 0.0;
        double totalLinuxMs = 0.0;

        for (NSString *tool in sortedManifestTools) {
            NSDictionary *entry = [manifest[tool] isKindOfClass:[NSDictionary class]] ? manifest[tool] : nil;
            if (!entry) continue;
            NSNumber *linuxNum = nil;
            NSDictionary *byXcode = [entry[@"linux_reference_ms_by_xcode"] isKindOfClass:[NSDictionary class]]
                ? entry[@"linux_reference_ms_by_xcode"] : nil;
            if (byXcode.count > 0 && hostXcodeKey.length > 0) {
                for (NSString *k in byXcode) {
                    if ([byXcode[k] isKindOfClass:[NSNumber class]] &&
                        PRLogicXcodeVersionMatchesKey(hostXcodeKey.UTF8String, k.UTF8String)) {
                        linuxNum = (NSNumber *)byXcode[k];
                        break;
                    }
                }
            }
            if (!linuxNum && [entry[@"linux_reference_ms"] isKindOfClass:[NSNumber class]]) {
                linuxNum = (NSNumber *)entry[@"linux_reference_ms"];
            }
            double linuxMs = linuxNum ? PRLogicSanitizeDurationMs(linuxNum.doubleValue) : 0.0;
            if (linuxMs <= 0.0) {
                [unmappedTools addObject:tool];
                continue;
            }

            expectedTools++;
            NSDictionary *row = rowByTool[tool];
            NSString *rowStatus = [row[@"status"] isKindOfClass:[NSString class]] ? (NSString *)row[@"status"] : nil;
            NSNumber *macNum = [row[@"duration_ms"] isKindOfClass:[NSNumber class]] ? (NSNumber *)row[@"duration_ms"] : nil;
            NSNumber *warmFlag = [row[@"warmMedianAvailable"] isKindOfClass:[NSNumber class]] ? (NSNumber *)row[@"warmMedianAvailable"] : nil;
            double macMs = macNum ? PRLogicSanitizeDurationMs(macNum.doubleValue) : 0.0;
            if (!row || (![rowStatus isEqualToString:@"pass"] && ![rowStatus isEqualToString:@"partial"]) ||
                macMs <= 0.0 || (warmFlag && !warmFlag.boolValue)) {
                [missingTools addObject:tool];
                continue;
            }

            double toolRatio = PRLogicComputePerfRatio(macMs, linuxMs);
            if (toolRatio < 0.0) {
                [missingTools addObject:tool];
                continue;
            }
            comparedTools++;
            if (toolRatio < 1.0) {
                toolsBelowParity++;
            }
            if (comparedTools == 1 || toolRatio < minRatio) {
                minRatio = toolRatio;
            }
            totalMacMs += macMs;
            totalLinuxMs += linuxMs;
            [comparisons addObject:@{
                @"tool": tool,
                @"status": rowStatus,
                @"mac_ms": @(macMs),
                @"linux_reference_ms": @(linuxMs),
                @"ratio": @(toolRatio),
                @"meetsParity": @(toolRatio >= 1.0),
            }];
        }

        double overallRatio = PRLogicComputePerfRatio(totalMacMs, totalLinuxMs);
        int pCode = PRLogicEvaluatePerfBaseline(isAppleSilicon ? 1 : 0,
                                                (chip.length > 0 && ![chip isEqualToString:@"unknown"]) ? 1 : 0,
                                                (osVer.length > 0 && ![osVer isEqualToString:@"unknown"]) ? 1 : 0,
                                                expectedTools,
                                                comparedTools,
                                                toolsBelowParity,
                                                comparedTools > 0 ? minRatio : 0.0);
        status = PRLogicCodeToCheckStatus(pCode);
        [log addObject:[NSString stringWithFormat:@"Architecture: %@", arch]];
        [log addObject:[NSString stringWithFormat:@"Chip model: %@", chip]];
        [log addObject:[NSString stringWithFormat:@"macOS version: %@", osVer]];
        [log addObject:[NSString stringWithFormat:@"Xcode version: %@", xcodeVer]];

        double (^fmtRatio)(double) = ^double(double r) {
            return (r < 1.0) ? floor(r * 1000.0) / 1000.0 : r;
        };

        if (comparisons.count > 0) {
            for (NSDictionary *cmp in comparisons) {
                double r = [cmp[@"ratio"] doubleValue];
                [log addObject:[NSString stringWithFormat:@"Same-workload [%@]: mac=%.3f ms, linux_ref=%.3f ms, ratio=%.3fx (mac/linux, %@)",
                                cmp[@"tool"],
                                [cmp[@"mac_ms"] doubleValue],
                                [cmp[@"linux_reference_ms"] doubleValue],
                                fmtRatio(r),
                                r >= 1.0 ? @"pass" : @"below 1:1"]];
            }
            if (missingTools.count > 0) {
                [log addObject:[NSString stringWithFormat:@"Missing same-workload measurements: %@",
                                [missingTools componentsJoinedByString:@", "]]];
            }
            [log addObject:[NSString stringWithFormat:@"Per-tool gate: %d/%d compared · %d below 1:1 · min ratio=%.3fx (target >= 1.000x)",
                            comparedTools, expectedTools, toolsBelowParity, fmtRatio(minRatio)]];
            if (overallRatio > 0.0) {
                [log addObject:[NSString stringWithFormat:@"Informational aggregate total (not used for gate): mac=%.3f ms, linux_ref=%.3f ms, ratio=%.3fx",
                                totalMacMs, totalLinuxMs, fmtRatio(overallRatio)]];
            }
            detail = [NSString stringWithFormat:@"%@ · %d/%d workloads · min %.3fx (mac/linux)%@",
                      chip.length > 0 ? chip : arch,
                      comparedTools,
                      expectedTools,
                      fmtRatio(minRatio),
                      toolsBelowParity > 0 ? [NSString stringWithFormat:@" · %d below 1:1", toolsBelowParity] : @""];
        } else {
            [log addObject:@"NEEDS HARDWARE: No matching same-workload oracle timings with Linux reference baselines were recorded in this run. perf_baseline requires per-tool mac/linux >= 1:1 ratio on every expected workload."];
            detail = [NSString stringWithFormat:@"%@ · %@ · Xcode: %@ (awaiting same-workload Linux ratio)",
                      chip.length > 0 ? chip : arch, osVer, xcodeVer];
        }

        if (unmappedTools.count > 0) {
            [log addObject:[NSString stringWithFormat:@"Excluded tools (no Linux reference timing): %@",
                            [unmappedTools componentsJoinedByString:@", "]]];
        }

        NSMutableDictionary<NSString *, id> *perfMeta = [hostMeta mutableCopy];
        perfMeta[@"expectedTools"] = @(expectedTools);
        perfMeta[@"comparedTools"] = @(comparedTools);
        perfMeta[@"toolsBelowParity"] = @(toolsBelowParity);
        perfMeta[@"minRatio"] = (comparedTools > 0) ? @(minRatio) : [NSNull null];
        perfMeta[@"missingTools"] = missingTools;
        perfMeta[@"unmappedTools"] = unmappedTools;
        perfMeta[@"macWorkloadMs"] = (comparisons.count > 0) ? @(totalMacMs) : [NSNull null];
        perfMeta[@"linuxReferenceMs"] = (comparisons.count > 0) ? @(totalLinuxMs) : [NSNull null];
        perfMeta[@"ratio"] = (overallRatio > 0.0) ? @(overallRatio) : [NSNull null];
        perfMeta[@"comparisons"] = comparisons;
        checkMeta = perfMeta;
    } else if ([checkID isEqualToString:@"gui_display"]) {
        NSNumber *scaleNum = windowInfo[@"scaleFactor"];
        double scale = scaleNum ? scaleNum.doubleValue : 0.0;
        BOOL hasWindow = [windowInfo[@"hasWindow"] boolValue];
        NSString *screenDesc = windowInfo[@"screenDescription"] ?: @"headless / no window server";

        // Verify Thai and English glyph shaping with CoreText.
        NSString *sampleText = @"iNIX Parity · ทดสอบภาษาไทย กขค 0123456789";
        NSDictionary *attrs = @{ (id)kCTFontAttributeName: [NSFont systemFontOfSize:13.0] };
        NSAttributedString *attr = [[NSAttributedString alloc] initWithString:sampleText attributes:attrs];
        CTLineRef line = CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)attr);
        CFIndex glyphCount = line ? CTLineGetGlyphCount(line) : 0;
        double lineWidth = line ? CTLineGetTypographicBounds(line, NULL, NULL, NULL) : 0.0;
        if (line) CFRelease(line);

        [log addObject:[NSString stringWithFormat:@"Window active: %@", hasWindow ? @"yes" : @"no (headless mode)"]];
        [log addObject:[NSString stringWithFormat:@"Backing scale factor: %.2fx", scale]];
        [log addObject:[NSString stringWithFormat:@"Screen: %@", screenDesc]];
        [log addObject:[NSString stringWithFormat:@"CoreText EN/TH sample: \"%@\"", sampleText]];
        [log addObject:[NSString stringWithFormat:@"CoreText glyph count: %ld, width: %.1f pt", (long)glyphCount, lineWidth]];
        NSString *mainThreadStatus = nil;
        if ([NSThread isMainThread]) {
            mainThreadStatus = @"running on main thread (process alive; external stall probe skipped)";
        } else {
            dispatch_semaphore_t pingSem = dispatch_semaphore_create(0);
            CFAbsoluteTime pingStart = CFAbsoluteTimeGetCurrent();
            dispatch_async(dispatch_get_main_queue(), ^{
                dispatch_semaphore_signal(pingSem);
            });
            dispatch_time_t pingDeadline = dispatch_time(DISPATCH_TIME_NOW, 2 * (int64_t)NSEC_PER_SEC);
            if (dispatch_semaphore_wait(pingSem, pingDeadline) == 0) {
                double pingMs = (CFAbsoluteTimeGetCurrent() - pingStart) * 1000.0;
                mainThreadStatus = [NSString stringWithFormat:@"yes (main-queue dispatch probe %.1f ms)", pingMs];
            } else {
                mainThreadStatus = @"no (main-queue dispatch probe timed out after 2.0 s)";
                status = PRWorstStatus(status, PRCheckStatusWarn);
            }
        }
        [log addObject:[NSString stringWithFormat:@"Main thread responsive: %@", mainThreadStatus]];

        if (glyphCount <= 0 || lineWidth <= 0.0) {
            status = PRCheckStatusFail;
        } else if (!hasWindow) {
            status = PRCheckStatusWarn;
        }
        detail = [NSString stringWithFormat:@"scale=%.1fx · EN/TH glyphs=%ld · width=%.0fpt",
                  scale, (long)glyphCount, lineWidth];
    } else if ([checkID isEqualToString:@"simulator_simctl"]) {
        NSDictionary<NSString *, NSString *> *xcodeEnv = PRXcodeDeveloperDirEnv();
        PRCommandOutput *rt = PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"simctl", @"list", @"runtimes", @"-j"], kPRCommandTimeoutSeconds, xcodeEnv);
        if (rt.exitCode != 0) {
            status = PRCheckStatusWarn;
            [log addObject:[NSString stringWithFormat:@"$ xcrun simctl list runtimes -j (exit %d)\n%@", rt.exitCode, rt.combinedText]];
            [log addObject:@"Install Xcode and Simulator runtimes (xcodebuild -downloadPlatform iOS) to enable simulator boot checks."];
            detail = @"Xcode Simulator runtimes unavailable on this host/VM.";
        } else {
            NSData *data = [rt.stdoutText dataUsingEncoding:NSUTF8StringEncoding];
            NSDictionary *json = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
            NSArray *runtimes = [json[@"runtimes"] isKindOfClass:[NSArray class]] ? json[@"runtimes"] : @[];
            NSMutableArray<NSString *> *availableNames = [NSMutableArray array];
            for (NSDictionary *item in runtimes) {
                BOOL avail = [item[@"isAvailable"] boolValue];
                NSString *name = item[@"name"] ?: item[@"identifier"] ?: @"runtime";
                if (avail) [availableNames addObject:name];
            }
            [log addObject:[NSString stringWithFormat:@"Available runtimes (%lu): %@",
                            (unsigned long)availableNames.count,
                            availableNames.count > 0 ? [availableNames componentsJoinedByString:@", "] : @"none"]];

            PRCommandOutput *dev = PRRunCommandWithTimeoutAndEnv(@"/usr/bin/xcrun", @[@"simctl", @"list", @"devices", @"available", @"-j"], kPRCommandTimeoutSeconds, xcodeEnv);
            [log addObject:[NSString stringWithFormat:@"$ xcrun simctl list devices available -j (exit %d)", dev.exitCode]];
            NSUInteger deviceCount = 0;
            if (dev.exitCode == 0) {
                NSData *dData = [dev.stdoutText dataUsingEncoding:NSUTF8StringEncoding];
                NSDictionary *dJson = dData ? [NSJSONSerialization JSONObjectWithData:dData options:0 error:nil] : nil;
                NSDictionary *devicesMap = [dJson[@"devices"] isKindOfClass:[NSDictionary class]] ? dJson[@"devices"] : @{};
                for (NSString *runtimeID in devicesMap) {
                    NSArray *list = devicesMap[runtimeID];
                    if ([list isKindOfClass:[NSArray class]]) {
                        deviceCount += list.count;
                    }
                }
            }
            [log addObject:[NSString stringWithFormat:@"Available simulator devices: %lu", (unsigned long)deviceCount]];

            if (availableNames.count == 0) {
                status = PRCheckStatusSkipped;
                detail = @"No Simulator runtimes installed. Run: xcodebuild -downloadPlatform iOS";
            } else {
                detail = [NSString stringWithFormat:@"%lu runtime(s) · %lu available device(s)",
                          (unsigned long)availableNames.count,
                          (unsigned long)deviceCount];
            }
        }
    }

    double elapsedMs = PRMonotonicElapsedMs(startTicks);
    check.status = status;
    check.summaryDetail = detail;
    check.diagnostics = [log componentsJoinedByString:@"\n\n"];
    check.durationMs = elapsedMs;
    check.durationSeconds = elapsedMs / 1000.0;
    check.sha256 = checkSHA256;
    check.metadata = checkMeta;
    return check;
}

+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                             targetPath:(nullable NSString *)targetPath {
    return [self buildReportDictionary:results language:language targetPath:targetPath hostMetadata:nil];
}

+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                             targetPath:(nullable NSString *)targetPath
                                           hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata {
    NSArray<NSString *> *paths = targetPath.length > 0 ? @[targetPath] : nil;
    return [self buildReportDictionary:results language:language targetPaths:paths hostMetadata:hostMetadata];
}

+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                            targetPaths:(nullable NSArray<NSString *> *)targetPaths
                                           hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata {
    NSUInteger passCount = 0, needsHwCount = 0, partialCount = 0, warnCount = 0, failCount = 0, skipCount = 0;
    NSMutableArray<NSDictionary<NSString *, id> *> *items = [NSMutableArray arrayWithCapacity:results.count];
    for (PRCheckResult *r in results) {
        if (r.status == PRCheckStatusPass) passCount++;
        else if (r.status == PRCheckStatusNeedsHardware) needsHwCount++;
        else if (r.status == PRCheckStatusPartial) partialCount++;
        else if (r.status == PRCheckStatusWarn) warnCount++;
        else if (r.status == PRCheckStatusFail) failCount++;
        else if (r.status == PRCheckStatusSkipped) skipCount++;
        [items addObject:[r toDictionaryForLanguage:language]];
    }

    NSProcessInfo *pi = [NSProcessInfo processInfo];
    BOOL includeHostName = [pi.environment[@"INIX_INCLUDE_HOSTNAME"] isEqualToString:@"1"];
    NSMutableArray<NSString *> *targetNames = [NSMutableArray array];
    for (NSString *p in (targetPaths ?: @[])) {
        if (p.length > 0) {
            [targetNames addObject:p.lastPathComponent ?: p];
        }
    }
    id reportTarget = targetNames.count > 0 ? [targetNames componentsJoinedByString:@", "] : [NSNull null];
    NSDictionary<NSString *, id> *hostMeta = hostMetadata ?: [self collectHostMetadata];
    NSMutableDictionary<NSString *, id> *report = [@{
        @"schema": @"inix.parity-runner.report.v1.1",
        @"generatedAt": PRNowISO8601(),
        @"language": [PRLocalizer codeForLanguage:language],
        @"bundleIdentifier": [NSBundle mainBundle].bundleIdentifier ?: @"dev.inix.parity-runner",
        @"bundleVersion": [[NSBundle mainBundle] objectForInfoDictionaryKey:@"CFBundleShortVersionString"] ?: @"1.1.0",
        @"hostOS": pi.operatingSystemVersionString ?: @"unknown",
        @"host": hostMeta,
        @"targetPath": reportTarget,
        @"targetPaths": targetNames,
        @"summary": @{
            @"total": @(results.count),
            @"pass": @(passCount),
            @"needs_hardware": @(needsHwCount),
            @"partial": @(partialCount),
            @"warn": @(warnCount),
            @"fail": @(failCount),
            @"skipped": @(skipCount),
        },
        @"checks": items,
    } mutableCopy];
    if (includeHostName) {
        report[@"hostName"] = pi.hostName ?: @"unknown";
    }
    return report;
}

+ (NSString *)renderHTMLReport:(NSDictionary<NSString *, id> *)report
                       results:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language {
    NSDictionary *summary = report[@"summary"];
    NSMutableString *rows = [NSMutableString string];
    for (PRCheckResult *r in results) {
        NSString *statusKey = [PRLocalizer statusKey:r.status];
        NSString *statusLabel = [PRLocalizer statusLabel:r.status language:language];
        NSString *title = [PRLocalizer text:r.titleKey language:language];
        NSString *summaryText = r.summaryDetail ?: [PRLocalizer text:r.summaryKey language:language];
        [rows appendFormat:
         @"<section class=\"card\">"
         @"<div class=\"row-head\">"
         @"<h2>%@</h2>"
         @"<span class=\"badge badge-%@\">%@</span>"
         @"</div>"
         @"<p class=\"summary\">%@</p>"
         @"<p class=\"meta\">%@: %.1f ms</p>"
         @"<details><summary>%@</summary><pre>%@</pre></details>"
         @"</section>\n",
         PRHtmlEscape(title),
         PRHtmlEscape(statusKey),
         PRHtmlEscape(statusLabel),
         PRHtmlEscape(summaryText),
         PRHtmlEscape([PRLocalizer text:@"report.duration" language:language]),
         PRLogicSanitizeDurationMs(r.durationMs > 0.0 ? r.durationMs : (r.durationSeconds * 1000.0)),
         PRHtmlEscape([PRLocalizer text:@"report.diagnostics" language:language]),
         PRHtmlEscape(PRRedactHomePath(r.diagnostics ?: @""))];
    }

    NSString *langCode = [PRLocalizer codeForLanguage:language];
    NSString *targetDisplay = ([report[@"targetPath"] isKindOfClass:[NSString class]])
        ? report[@"targetPath"]
        : [PRLocalizer text:@"target.self" language:language];

    return [NSString stringWithFormat:
            @"<!DOCTYPE html>\n"
            @"<html lang=\"%@\">\n<head>\n"
            @"<meta charset=\"utf-8\">\n"
            @"<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            @"<title>%@</title>\n"
            @"<style>\n"
            @"body{font-family:-apple-system,BlinkMacSystemFont,'Noto Sans Thai',sans-serif;background:#0b1220;color:#eaf0fb;margin:0;padding:24px;line-height:1.5}\n"
            @"main{max-width:960px;margin:0 auto}\n"
            @"header{border-bottom:1px solid #26324d;padding-bottom:16px;margin-bottom:20px}\n"
            @"h1{margin:0 0 6px;font-size:22px}h2{margin:0;font-size:15px}\n"
            @".meta{color:#9ab0d1;font-size:12px;margin:4px 0}\n"
            @".stats{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0}\n"
            @".stat{background:#121b2e;border:1px solid #26324d;border-radius:8px;padding:8px 14px;font-size:13px}\n"
            @".card{background:#121b2e;border:1px solid #26324d;border-radius:10px;padding:16px;margin-bottom:12px;min-width:0;overflow-x:clip}\n"
            @".row-head{display:flex;justify-content:space-between;align-items:center;gap:12px}\n"
            @".badge{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}\n"
            @".badge-pass{background:#123828;color:#6ee7b7}.badge-needs_hardware{background:#3b2f10;color:#fde047}\n"
            @".badge-partial{background:#3b2d10;color:#fcd34d}.badge-warn{background:#3b2a10;color:#fdba74}\n"
            @".badge-fail{background:#3d161b;color:#fca5a5}.badge-skipped{background:#1e293b;color:#cbd5e1}\n"
            @".summary{margin:8px 0 4px;font-size:13px;color:#d6e0f2}\n"
            @"pre{background:#070c17;border:1px solid #1e293b;border-radius:8px;padding:12px;overflow-x:auto;font-size:12px;white-space:pre-wrap;word-break:break-word}\n"
            @"</style>\n</head>\n<body>\n<main>\n"
            @"<header><h1>%@</h1>"
            @"<p class=\"meta\">%@: %@ · %@: %@ · %@: %@</p>"
            @"<p class=\"meta\">%@: %@</p>"
            @"<div class=\"stats\">"
            @"<div class=\"stat\">%@: %@</div>"
            @"<div class=\"stat\">%@: %@</div>"
            @"<div class=\"stat\">%@: %@</div>"
            @"<div class=\"stat\">%@: %@</div>"
            @"<div class=\"stat\">%@: %@</div>"
            @"<div class=\"stat\">%@: %@</div>"
            @"</div></header>\n%@\n</main>\n</body>\n</html>\n",
            PRHtmlEscape(langCode),
            PRHtmlEscape([PRLocalizer text:@"report.heading" language:language]),
            PRHtmlEscape([PRLocalizer text:@"report.heading" language:language]),
            PRHtmlEscape([PRLocalizer text:@"report.generated" language:language]),
            PRHtmlEscape(report[@"generatedAt"]),
            PRHtmlEscape([PRLocalizer text:@"report.language" language:language]),
            PRHtmlEscape(langCode),
            PRHtmlEscape([PRLocalizer text:@"report.host" language:language]),
            PRHtmlEscape(report[@"hostOS"]),
            PRHtmlEscape([PRLocalizer text:@"report.target" language:language]),
            PRHtmlEscape(targetDisplay),
            PRHtmlEscape([PRLocalizer text:@"status.pass" language:language]), summary[@"pass"],
            PRHtmlEscape([PRLocalizer text:@"status.needs_hardware" language:language]), summary[@"needs_hardware"],
            PRHtmlEscape([PRLocalizer text:@"status.partial" language:language]), summary[@"partial"],
            PRHtmlEscape([PRLocalizer text:@"status.warn" language:language]), summary[@"warn"],
            PRHtmlEscape([PRLocalizer text:@"status.fail" language:language]), summary[@"fail"],
            PRHtmlEscape([PRLocalizer text:@"status.skipped" language:language]), summary[@"skipped"],
            rows];
}

+ (BOOL)writeReportFromResults:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language
                    targetPath:(nullable NSString *)targetPath
                   toDirectory:(NSString *)outputDir
                  writtenPaths:(NSMutableArray<NSString *> * _Nullable)writtenPaths
                         error:(NSError * _Nullable * _Nullable)error {
    return [self writeReportFromResults:results
                               language:language
                             targetPath:targetPath
                           hostMetadata:nil
                            toDirectory:outputDir
                           writtenPaths:writtenPaths
                                  error:error];
}

+ (BOOL)writeReportFromResults:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language
                    targetPath:(nullable NSString *)targetPath
                  hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata
                   toDirectory:(NSString *)outputDir
                  writtenPaths:(NSMutableArray<NSString *> * _Nullable)writtenPaths
                         error:(NSError * _Nullable * _Nullable)error {
    NSArray<NSString *> *paths = targetPath.length > 0 ? @[targetPath] : nil;
    return [self writeReportFromResults:results
                               language:language
                            targetPaths:paths
                           hostMetadata:hostMetadata
                            toDirectory:outputDir
                           writtenPaths:writtenPaths
                                  error:error];
}

+ (BOOL)writeReportFromResults:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language
                   targetPaths:(nullable NSArray<NSString *> *)targetPaths
                  hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata
                   toDirectory:(NSString *)outputDir
                  writtenPaths:(NSMutableArray<NSString *> * _Nullable)writtenPaths
                         error:(NSError * _Nullable * _Nullable)error {
    NSFileManager *fm = [NSFileManager defaultManager];
    if (![fm createDirectoryAtPath:outputDir withIntermediateDirectories:YES attributes:nil error:error]) {
        return NO;
    }

    NSDateFormatter *stampFmt = [[NSDateFormatter alloc] init];
    stampFmt.locale = [NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];
    stampFmt.dateFormat = @"yyyyMMdd-HHmmss";
    NSString *stamp = [stampFmt stringFromDate:[NSDate date]];

    NSDictionary *report = [self buildReportDictionary:results language:language targetPaths:targetPaths hostMetadata:hostMetadata];
    NSData *jsonData = [NSJSONSerialization dataWithJSONObject:report
                                                       options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys
                                                         error:error];
    if (!jsonData) return NO;

    NSString *jsonPath = [outputDir stringByAppendingPathComponent:
                          [NSString stringWithFormat:@"inix-parity-report-%@.json", stamp]];
    if (![jsonData writeToFile:jsonPath options:NSDataWritingAtomic error:error]) {
        return NO;
    }

    NSString *html = [self renderHTMLReport:report results:results language:language];
    NSString *htmlPath = [outputDir stringByAppendingPathComponent:
                          [NSString stringWithFormat:@"inix-parity-report-%@.html", stamp]];
    if (![html writeToFile:htmlPath atomically:YES encoding:NSUTF8StringEncoding error:error]) {
        return NO;
    }

    if (writtenPaths) {
        [writtenPaths addObject:jsonPath];
        [writtenPaths addObject:htmlPath];
    }
    return YES;
}

@end
