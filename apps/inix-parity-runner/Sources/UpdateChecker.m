#import "ParityRunner.h"
#import "ReleaseTargetsLogic.h"
#import <CommonCrypto/CommonDigest.h>
#import <Security/Security.h>
#import <sys/stat.h>
#import <unistd.h>

static NSString *const kPRUpdateTagPrefix = @"inix-parity-runner-v";
static NSString *const kPRUpdateErrorDomain = @"PRUpdateCheckerErrorDomain";
static NSString *const kPRReleasesFeed = @"https://github.com/DynacomSolutions/iNIX/releases.atom";
static NSString *const kPRReleasesAPI = @"https://api.github.com/repos/DynacomSolutions/iNIX/releases?per_page=20";
static NSString *const kPRGitHubDownloadPrefix = @"/DynacomSolutions/iNIX/releases/download/";
static NSString *const kPRReleaseAssetPathPrefix = @"/github-production-release-asset/";
static const unsigned long long kPRMaxAtomFeedBytes = 2ULL * 1024ULL * 1024ULL;
static const unsigned long long kPRMaxUpdateChecksumsBytes = 256ULL * 1024ULL;
static const NSUInteger kPRMaxAtomTags = 64;

static NSError *PRUpdateError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:kPRUpdateErrorDomain
                               code:code
                           userInfo:@{ NSLocalizedDescriptionKey: message ?: @"Update error" }];
}

static BOOL PRCreatePrivateDirectory(NSString *path, NSError **error) {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSDictionary *attrs = @{ NSFilePosixPermissions: @(0700) };
    if (![fm createDirectoryAtPath:path withIntermediateDirectories:YES attributes:attrs error:error]) {
        return NO;
    }
    chmod([path fileSystemRepresentation], 0700);
    return YES;
}

static BOOL PRHasSafeURLShape(NSURL *url) {
    if (!url) return NO;
    if (![url.scheme.lowercaseString isEqualToString:@"https"]) return NO;
    if (url.user.length > 0 || url.password.length > 0) return NO;
    if (url.port != nil && url.port.integerValue != 443) return NO;
    NSString *path = url.path ?: @"";
    if ([path containsString:@".."]) return NO;
    for (NSString *segment in url.pathComponents) {
        if ([segment isEqualToString:@".."]) return NO;
    }
    return YES;
}

static BOOL PRIsAllowedAPIURL(NSURL *url) {
    if (!PRHasSafeURLShape(url)) return NO;
    NSString *host = url.host.lowercaseString;
    NSString *path = url.path ?: @"";
    return [host isEqualToString:@"api.github.com"] && [path hasPrefix:@"/repos/DynacomSolutions/iNIX/"];
}

static BOOL PRIsSafeBundleID(NSString *bundleID) {
    if (bundleID.length == 0 || [bundleID containsString:@".."] || [bundleID hasSuffix:@"."]) {
        return NO;
    }
    NSCharacterSet *allowed = [NSCharacterSet characterSetWithCharactersInString:
                               @"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-"];
    if ([bundleID rangeOfCharacterFromSet:[allowed invertedSet]].location != NSNotFound) {
        return NO;
    }
    unichar first = [bundleID characterAtIndex:0];
    return [[NSCharacterSet alphanumericCharacterSet] characterIsMember:first];
}

static BOOL PRIsSafeTeamID(NSString *teamID) {
    if (teamID.length == 0) return NO;
    NSCharacterSet *allowed = [NSCharacterSet characterSetWithCharactersInString:@"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"];
    return [teamID rangeOfCharacterFromSet:[allowed invertedSet]].location == NSNotFound;
}

static NSString * _Nullable PRCurrentAppTeamIdentifier(NSError **error) {
    SecCodeRef selfCode = NULL;
    OSStatus status = SecCodeCopySelf(kSecCSDefaultFlags, &selfCode);
    if (status != errSecSuccess || selfCode == NULL) {
        if (error) {
            *error = PRUpdateError(40, [NSString stringWithFormat:@"Unable to inspect running app signature (OSStatus %d).", (int)status]);
        }
        return nil;
    }
    CFDictionaryRef info = NULL;
    status = SecCodeCopySigningInformation(selfCode, kSecCSSigningInformation, &info);
    CFRelease(selfCode);
    if (status != errSecSuccess || info == NULL) {
        if (error) {
            *error = PRUpdateError(41, [NSString stringWithFormat:@"Unable to read signing metadata (OSStatus %d).", (int)status]);
        }
        return nil;
    }
    NSDictionary *dict = (__bridge_transfer NSDictionary *)info;
    NSString *teamID = [dict[(__bridge NSString *)kSecCodeInfoTeamIdentifier] isKindOfClass:[NSString class]]
        ? (NSString *)dict[(__bridge NSString *)kSecCodeInfoTeamIdentifier]
        : nil;
    if (!PRIsSafeTeamID(teamID)) {
        if (error) {
            *error = PRUpdateError(42, @"Running app is not signed with a Developer ID Team ID; automatic updates are disabled.");
        }
        return nil;
    }
    return teamID;
}

static BOOL PRIsRealDirectoryNotSymlink(NSString *path) {
    struct stat st;
    if (lstat([path fileSystemRepresentation], &st) != 0) {
        return NO;
    }
    return S_ISDIR(st.st_mode) && !S_ISLNK(st.st_mode);
}

static BOOL PRIsTargetBundleReplaceable(NSString *targetAppPath, NSError **error) {
    if (targetAppPath.length == 0) {
        if (error) *error = PRUpdateError(43, @"Unable to determine running app bundle path.");
        return NO;
    }
    if ([targetAppPath containsString:@"/AppTranslocation/"]) {
        if (error) {
            *error = PRUpdateError(44, @"App is running under macOS App Translocation. Move it to /Applications before updating.");
        }
        return NO;
    }
    NSString *parentDir = [targetAppPath stringByDeletingLastPathComponent];
    if (parentDir.length == 0 || access([parentDir fileSystemRepresentation], W_OK) != 0) {
        if (error) {
            *error = PRUpdateError(45, @"App location is not writable (for example, a read-only DMG). Move it to /Applications before updating.");
        }
        return NO;
    }
    return YES;
}

static BOOL PRRunTool(NSString *toolPath,
                      NSArray<NSString *> *arguments,
                      NSString * _Nullable *stdoutOut,
                      NSString * _Nullable *stderrOut,
                      int *exitCodeOut) {
    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:toolPath];
    task.arguments = arguments;

    NSPipe *outPipe = [NSPipe pipe];
    NSPipe *errPipe = [NSPipe pipe];
    task.standardOutput = outPipe;
    task.standardError = errPipe;

    NSError *launchErr = nil;
    if (![task launchAndReturnError:&launchErr]) {
        if (stderrOut) *stderrOut = launchErr.localizedDescription ?: @"Failed to launch tool";
        if (exitCodeOut) *exitCodeOut = -1;
        return NO;
    }

    NSData *outData = [[outPipe fileHandleForReading] readDataToEndOfFile];
    NSData *errData = [[errPipe fileHandleForReading] readDataToEndOfFile];
    [task waitUntilExit];

    if (stdoutOut) {
        *stdoutOut = [[NSString alloc] initWithData:outData encoding:NSUTF8StringEncoding] ?: @"";
    }
    if (stderrOut) {
        *stderrOut = [[NSString alloc] initWithData:errData encoding:NSUTF8StringEncoding] ?: @"";
    }
    if (exitCodeOut) *exitCodeOut = task.terminationStatus;
    return task.terminationStatus == 0;
}

static NSString *PRShellSingleQuote(NSString *value) {
    NSString *escaped = [value stringByReplacingOccurrencesOfString:@"'" withString:@"'\"'\"'"];
    return [NSString stringWithFormat:@"'%@'", escaped];
}

@implementation PRAppVersion

+ (nullable instancetype)parseVersionString:(NSString *)versionString
                                buildString:(nullable NSString *)buildString {
    if (versionString.length == 0) return nil;
    NSString *trimmed = [versionString stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if ([trimmed hasPrefix:@"v"] || [trimmed hasPrefix:@"V"]) {
        trimmed = [trimmed substringFromIndex:1];
    }

    // Split optional -<build> suffix when embedded in a release tag.
    NSString *core = trimmed;
    NSString *embeddedBuild = nil;
    NSRange dashRange = [trimmed rangeOfString:@"-"];
    if (dashRange.location != NSNotFound) {
        core = [trimmed substringToIndex:dashRange.location];
        embeddedBuild = [trimmed substringFromIndex:dashRange.location + 1];
    }

    NSArray<NSString *> *parts = [core componentsSeparatedByString:@"."];
    if (parts.count < 1 || parts.count > 3) return nil;

    NSCharacterSet *nonDigits = [[NSCharacterSet decimalDigitCharacterSet] invertedSet];
    NSInteger nums[3] = {0, 0, 0};
    for (NSUInteger i = 0; i < parts.count; i++) {
        NSString *p = parts[i];
        if (p.length == 0 || [p rangeOfCharacterFromSet:nonDigits].location != NSNotFound) {
            return nil;
        }
        nums[i] = p.integerValue;
    }

    NSInteger build = 0;
    NSString *buildCandidate = buildString.length > 0 ? buildString : embeddedBuild;
    if (buildCandidate.length > 0) {
        NSString *bTrim = [buildCandidate stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        if ([bTrim rangeOfCharacterFromSet:nonDigits].location == NSNotFound) {
            build = bTrim.integerValue;
        }
    }

    PRAppVersion *v = [[PRAppVersion alloc] init];
    v.major = nums[0];
    v.minor = nums[1];
    v.patch = nums[2];
    v.build = build;
    v.rawString = [NSString stringWithFormat:@"%ld.%ld.%ld", (long)nums[0], (long)nums[1], (long)nums[2]];
    return v;
}

+ (instancetype)currentBundleVersion {
    NSDictionary *info = [[NSBundle mainBundle] infoDictionary];
    NSString *shortVer = [info[@"CFBundleShortVersionString"] isKindOfClass:[NSString class]]
        ? (NSString *)info[@"CFBundleShortVersionString"]
        : @"";
    NSString *buildVer = [info[@"CFBundleVersion"] isKindOfClass:[NSString class]]
        ? (NSString *)info[@"CFBundleVersion"]
        : @"";
    PRAppVersion *parsed = [self parseVersionString:shortVer buildString:buildVer];
    if (parsed) {
        return parsed;
    }
    PRAppVersion *unknown = [[PRAppVersion alloc] init];
    unknown.major = 0;
    unknown.minor = 0;
    unknown.patch = 0;
    unknown.build = 0;
    unknown.rawString = shortVer.length > 0 ? shortVer : @"0.0.0";
    return unknown;
}

- (NSComparisonResult)compare:(PRAppVersion *)other {
    if (self.major != other.major) return self.major < other.major ? NSOrderedAscending : NSOrderedDescending;
    if (self.minor != other.minor) return self.minor < other.minor ? NSOrderedAscending : NSOrderedDescending;
    if (self.patch != other.patch) return self.patch < other.patch ? NSOrderedAscending : NSOrderedDescending;
    if (self.build != other.build) return self.build < other.build ? NSOrderedAscending : NSOrderedDescending;
    return NSOrderedSame;
}

- (NSString *)displayString {
    if (self.build > 0) {
        return [NSString stringWithFormat:@"%@ (%ld)", self.rawString, (long)self.build];
    }
    return self.rawString;
}

@end

@implementation PRUpdateRelease
@end

@interface PRSafeRedirectDelegate : NSObject <NSURLSessionTaskDelegate>
@property (assign, nonatomic) BOOL apiMode;
@property (assign, nonatomic) BOOL feedMode;
@end

@implementation PRSafeRedirectDelegate
- (void)URLSession:(NSURLSession *)session
              task:(NSURLSessionTask *)task
willPerformHTTPRedirection:(NSHTTPURLResponse *)response
        newRequest:(NSURLRequest *)request
 completionHandler:(void (^)(NSURLRequest * _Nullable))completionHandler {
    (void)session;
    (void)task;
    (void)response;
    NSURL *url = request.URL;
    BOOL allowed = NO;
    if (self.feedMode) {
        const char *urlC = url.absoluteString.UTF8String;
        allowed = (urlC != NULL && PRRelIsAllowedGitHubFeedURL(urlC) != 0);
    } else if (self.apiMode) {
        allowed = PRIsAllowedAPIURL(url);
    } else {
        allowed = [PRUpdateChecker isAllowedRedirectURL:url];
    }
    completionHandler(allowed ? request : nil);
}
@end

@implementation PRUpdateChecker

+ (NSURL *)releasesAPIURL {
    return [NSURL URLWithString:kPRReleasesAPI];
}

+ (BOOL)isAllowedDownloadURL:(NSURL *)url {
    if (!PRHasSafeURLShape(url)) return NO;
    NSString *host = url.host.lowercaseString;
    NSString *path = url.path ?: @"";
    if ([host isEqualToString:@"github.com"]) {
        return [path hasPrefix:kPRGitHubDownloadPrefix];
    }
    return NO;
}

+ (BOOL)isAllowedRedirectURL:(NSURL *)url {
    if ([self isAllowedDownloadURL:url]) return YES;
    if (!PRHasSafeURLShape(url)) return NO;
    NSString *host = url.host.lowercaseString;
    NSString *path = url.path ?: @"";
    if ([host isEqualToString:@"objects.githubusercontent.com"]) {
        return path.length > 1;
    }
    if ([host isEqualToString:@"release-assets.githubusercontent.com"]) {
        return [path hasPrefix:kPRReleaseAssetPathPrefix];
    }
    return NO;
}

+ (nullable NSString *)expectedSHA256ForAssetName:(NSString *)assetName
                                   inChecksumsText:(NSString *)checksumsText {
    if (assetName.length == 0 || checksumsText.length == 0) return nil;
    NSArray<NSString *> *lines = [checksumsText componentsSeparatedByCharactersInSet:[NSCharacterSet newlineCharacterSet]];
    for (NSString *raw in lines) {
        NSString *line = [raw stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        if (line.length < 66) continue;
        NSString *digest = [[line substringToIndex:64] lowercaseString];
        NSCharacterSet *nonHex = [[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"] invertedSet];
        if ([digest rangeOfCharacterFromSet:nonHex].location != NSNotFound) continue;
        NSString *rest = [[line substringFromIndex:64] stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceCharacterSet]];
        if ([rest hasPrefix:@"*"]) {
            rest = [rest substringFromIndex:1];
        }
        if ([rest isEqualToString:assetName]) {
            return digest;
        }
    }
    return nil;
}

+ (NSString *)sha256HexForFileAtPath:(NSString *)path error:(NSError **)error {
    NSInputStream *stream = [NSInputStream inputStreamWithFileAtPath:path];
    if (!stream) {
        if (error) *error = PRUpdateError(10, @"Unable to open downloaded file for SHA-256 verification.");
        return @"";
    }
    [stream open];
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    uint8_t buf[32768];
    while ([stream hasBytesAvailable]) {
        NSInteger n = [stream read:buf maxLength:sizeof(buf)];
        if (n < 0) {
            NSError *sErr = stream.streamError;
            [stream close];
            if (error) *error = sErr ?: PRUpdateError(11, @"Read error while hashing file.");
            return @"";
        }
        if (n == 0) break;
        CC_SHA256_Update(&ctx, buf, (CC_LONG)n);
    }
    [stream close];

    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(digest, &ctx);
    NSMutableString *hex = [NSMutableString stringWithCapacity:CC_SHA256_DIGEST_LENGTH * 2];
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) {
        [hex appendFormat:@"%02x", digest[i]];
    }
    return hex;
}

+ (nullable PRUpdateRelease *)findNewerReleaseInJSON:(id)jsonObject
                                      currentVersion:(PRAppVersion *)currentVersion
                                               error:(NSError **)error {
    if (![jsonObject isKindOfClass:[NSArray class]]) {
        if (error) *error = PRUpdateError(1, @"Unexpected GitHub Releases API response format.");
        return nil;
    }

    PRUpdateRelease *best = nil;
    for (id entry in (NSArray *)jsonObject) {
        if (![entry isKindOfClass:[NSDictionary class]]) continue;
        NSDictionary *dict = (NSDictionary *)entry;
        if ([dict[@"draft"] boolValue] || [dict[@"prerelease"] boolValue]) continue;

        NSString *tag = [dict[@"tag_name"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"tag_name"] : nil;
        if (!tag || ![tag hasPrefix:kPRUpdateTagPrefix]) continue;

        NSString *verPart = [tag substringFromIndex:kPRUpdateTagPrefix.length];
        PRAppVersion *candidateVer = [PRAppVersion parseVersionString:verPart buildString:nil];
        if (!candidateVer) continue;
        if ([candidateVer compare:currentVersion] != NSOrderedDescending) continue;

        NSArray *assets = [dict[@"assets"] isKindOfClass:[NSArray class]] ? (NSArray *)dict[@"assets"] : nil;
        if (!assets) continue;

        NSURL *zipURL = nil;
        NSURL *shaURL = nil;
        for (id assetObj in assets) {
            if (![assetObj isKindOfClass:[NSDictionary class]]) continue;
            NSDictionary *asset = (NSDictionary *)assetObj;
            NSString *name = [asset[@"name"] isKindOfClass:[NSString class]] ? (NSString *)asset[@"name"] : @"";
            NSString *dlStr = [asset[@"browser_download_url"] isKindOfClass:[NSString class]]
                ? (NSString *)asset[@"browser_download_url"]
                : @"";
            NSURL *dlURL = dlStr.length > 0 ? [NSURL URLWithString:dlStr] : nil;
            if (!dlURL || ![self isAllowedDownloadURL:dlURL]) continue;

            if ([name hasPrefix:@"iNIX-Parity-Runner-"] && [name hasSuffix:@"-arm64.zip"]) {
                zipURL = dlURL;
            } else if ([name isEqualToString:@"SHA256SUMS"]) {
                shaURL = dlURL;
            }
        }

        if (!zipURL || !shaURL) continue;
        if (!best || [candidateVer compare:best.version] == NSOrderedDescending) {
            PRUpdateRelease *rel = [[PRUpdateRelease alloc] init];
            rel.tagName = tag;
            rel.version = candidateVer;
            rel.zipDownloadURL = zipURL;
            rel.checksumsDownloadURL = shaURL;
            NSString *htmlStr = [dict[@"html_url"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"html_url"] : nil;
            rel.releasePageURL = htmlStr.length > 0 ? [NSURL URLWithString:htmlStr] : nil;
            best = rel;
        }
    }
    return best;
}

+ (void)checkForUpdatesViaAPIWithCurrentVersion:(PRAppVersion *)currentVersion
                                     completion:(void (^)(PRUpdateRelease * _Nullable release,
                                                          NSError * _Nullable error))completion {
    NSMutableURLRequest *mutableReq = [NSMutableURLRequest requestWithURL:[self releasesAPIURL]
                                                              cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                          timeoutInterval:20.0];
    [mutableReq setValue:@"application/vnd.github+json" forHTTPHeaderField:@"Accept"];
    [mutableReq setValue:@"iNIX-Parity-Runner-Updater" forHTTPHeaderField:@"User-Agent"];

    PRSafeRedirectDelegate *delegate = [[PRSafeRedirectDelegate alloc] init];
    delegate.apiMode = YES;
    NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    cfg.timeoutIntervalForRequest = 20.0;
    cfg.timeoutIntervalForResource = 30.0;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg delegate:delegate delegateQueue:nil];

    NSURLSessionDataTask *task = [session dataTaskWithRequest:mutableReq
                                            completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        [session finishTasksAndInvalidate];
        if (error) {
            dispatch_async(dispatch_get_main_queue(), ^{ completion(nil, error); });
            return;
        }
        NSHTTPURLResponse *http = [response isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)response : nil;
        if (!http || http.statusCode < 200 || http.statusCode >= 300) {
            NSInteger code = http ? http.statusCode : 0;
            NSString *msg = (code == 403 || code == 429)
                ? [NSString stringWithFormat:@"GitHub Releases API returned HTTP %ld (rate limit exceeded; try again later).", (long)code]
                : [NSString stringWithFormat:@"GitHub Releases API returned HTTP %ld.", (long)code];
            NSError *httpErr = PRUpdateError(2, msg);
            dispatch_async(dispatch_get_main_queue(), ^{ completion(nil, httpErr); });
            return;
        }
        NSError *jsonErr = nil;
        id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:&jsonErr];
        if (!obj || jsonErr) {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(nil, jsonErr ?: PRUpdateError(3, @"Failed to parse GitHub Releases API JSON."));
            });
            return;
        }
        NSError *parseErr = nil;
        PRUpdateRelease *release = [self findNewerReleaseInJSON:obj currentVersion:currentVersion error:&parseErr];
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(release, parseErr);
        });
    }];
    [task resume];
}

+ (nullable NSData *)fetchChecksumsSynchronously:(NSURL *)shaURL error:(NSError **)error {
    if (!shaURL || !PRRelIsAllowedDownloadURL(shaURL.absoluteString.UTF8String)) {
        if (error) *error = PRUpdateError(20, @"Blocked SHA256SUMS download from disallowed URL.");
        return nil;
    }
    NSMutableURLRequest *shaReq = [NSMutableURLRequest requestWithURL:shaURL
                                                          cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                      timeoutInterval:20.0];
    [shaReq setValue:@"iNIX-Parity-Runner" forHTTPHeaderField:@"User-Agent"];

    PRSafeRedirectDelegate *dlDelegate = [[PRSafeRedirectDelegate alloc] init];
    dlDelegate.apiMode = NO;
    dlDelegate.feedMode = NO;
    NSURLSessionConfiguration *dlCfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    dlCfg.timeoutIntervalForRequest = 20.0;
    dlCfg.timeoutIntervalForResource = 30.0;
    NSURLSession *dlSession = [NSURLSession sessionWithConfiguration:dlCfg delegate:dlDelegate delegateQueue:nil];

    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    __block NSData *outData = nil;
    __block NSError *outErr = nil;

    NSURLSessionDataTask *shaTask = [dlSession dataTaskWithRequest:shaReq
                                                 completionHandler:^(NSData *shaData, NSURLResponse *shaResp, NSError *shaErr) {
        [dlSession finishTasksAndInvalidate];
        NSHTTPURLResponse *shaHTTP = [shaResp isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)shaResp : nil;
        if (shaErr) {
            outErr = shaErr;
        } else if (!shaHTTP || shaHTTP.statusCode < 200 || shaHTTP.statusCode >= 300 || !shaData) {
            outErr = PRUpdateError(22, [NSString stringWithFormat:@"SHA256SUMS returned HTTP %ld.", (long)(shaHTTP ? shaHTTP.statusCode : 0)]);
        } else if ((shaHTTP.expectedContentLength > 0 && (unsigned long long)shaHTTP.expectedContentLength > kPRMaxUpdateChecksumsBytes) ||
                   shaData.length > kPRMaxUpdateChecksumsBytes) {
            outErr = PRUpdateError(23, @"SHA256SUMS exceeded size limit.");
        } else {
            outData = shaData;
        }
        dispatch_semaphore_signal(sem);
    }];
    [shaTask resume];
    dispatch_semaphore_wait(sem, DISPATCH_TIME_FOREVER);

    if (!outData && error) *error = outErr ?: PRUpdateError(24, @"Empty SHA256SUMS response.");
    return outData;
}

+ (void)checkForUpdatesWithCurrentVersion:(PRAppVersion *)currentVersion
                               completion:(void (^)(PRUpdateRelease * _Nullable release,
                                                    NSError * _Nullable error))completion {
    if (!PRRelIsAllowedGitHubFeedURL(kPRReleasesFeed.UTF8String)) {
        [self checkForUpdatesViaAPIWithCurrentVersion:currentVersion completion:completion];
        return;
    }
    NSURL *feedURL = [NSURL URLWithString:kPRReleasesFeed];
    NSMutableURLRequest *feedReq = [NSMutableURLRequest requestWithURL:feedURL
                                                           cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                       timeoutInterval:20.0];
    [feedReq setValue:@"application/atom+xml, application/xml;q=0.9, */*;q=0.8" forHTTPHeaderField:@"Accept"];
    [feedReq setValue:@"iNIX-Parity-Runner" forHTTPHeaderField:@"User-Agent"];

    PRSafeRedirectDelegate *feedDelegate = [[PRSafeRedirectDelegate alloc] init];
    feedDelegate.feedMode = YES;
    NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    cfg.timeoutIntervalForRequest = 20.0;
    cfg.timeoutIntervalForResource = 30.0;
    NSURLSession *feedSession = [NSURLSession sessionWithConfiguration:cfg delegate:feedDelegate delegateQueue:nil];

    NSURLSessionDataTask *task = [feedSession dataTaskWithRequest:feedReq
                                                completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        [feedSession finishTasksAndInvalidate];
        NSHTTPURLResponse *http = [response isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)response : nil;
        if (error || !http || http.statusCode < 200 || http.statusCode >= 300 || !data ||
            (http.expectedContentLength > 0 && (unsigned long long)http.expectedContentLength > kPRMaxAtomFeedBytes) ||
            data.length > kPRMaxAtomFeedBytes) {
            [self checkForUpdatesViaAPIWithCurrentVersion:currentVersion completion:completion];
            return;
        }
        NSString *xml = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
        if (!xml || xml.length == 0) {
            [self checkForUpdatesViaAPIWithCurrentVersion:currentVersion completion:completion];
            return;
        }

        char tags[kPRMaxAtomTags][129];
        int tagCount = PRRelExtractAtomReleaseTags(xml.UTF8String, &tags[0][0], sizeof(tags[0]), kPRMaxAtomTags);
        if (tagCount == 0) {
            [self checkForUpdatesViaAPIWithCurrentVersion:currentVersion completion:completion];
            return;
        }

        // Collect strictly newer stable tags (reject prereleases like -pre, -rc, -alpha, -beta).
        BOOL sawStableParityTag = NO;
        NSMutableArray<NSDictionary<NSString *, id> *> *candidates = [NSMutableArray array];
        for (int i = 0; i < tagCount; i++) {
            if (!PRRelIsStableParityRunnerTag(tags[i])) continue;
            NSString *tag = [NSString stringWithUTF8String:tags[i]];
            if (!tag || ![tag hasPrefix:kPRUpdateTagPrefix]) continue;
            NSString *verPart = [tag substringFromIndex:kPRUpdateTagPrefix.length];
            PRAppVersion *candidateVer = [PRAppVersion parseVersionString:verPart buildString:nil];
            if (!candidateVer) continue;
            sawStableParityTag = YES;
            if ([candidateVer compare:currentVersion] != NSOrderedDescending) continue;
            [candidates addObject:@{ @"tag": tag, @"version": candidateVer }];
        }
        if (!sawStableParityTag) {
            [self checkForUpdatesViaAPIWithCurrentVersion:currentVersion completion:completion];
            return;
        }
        if (candidates.count == 0) {
            dispatch_async(dispatch_get_main_queue(), ^{ completion(nil, nil); });
            return;
        }

        [candidates sortUsingComparator:^NSComparisonResult(NSDictionary<NSString *, id> *a, NSDictionary<NSString *, id> *b) {
            PRAppVersion *va = a[@"version"];
            PRAppVersion *vb = b[@"version"];
            return [vb compare:va];
        }];

        // Iterate newest-first until a stable candidate has a valid iNIX-Parity-Runner-*-arm64.zip in SHA256SUMS.
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            BOOL sawFetchFailure = NO;
            for (NSDictionary<NSString *, id> *cand in candidates) {
                NSString *tag = cand[@"tag"];
                PRAppVersion *ver = cand[@"version"];
                NSString *shaURLStr = [NSString stringWithFormat:@"https://github.com/DynacomSolutions/iNIX/releases/download/%@/SHA256SUMS", tag];
                if (!PRRelIsAllowedDownloadURL(shaURLStr.UTF8String)) {
                    sawFetchFailure = YES;
                    continue;
                }
                NSURL *shaURL = [NSURL URLWithString:shaURLStr];
                NSError *shaErr = nil;
                NSData *shaData = [self fetchChecksumsSynchronously:shaURL error:&shaErr];
                if (!shaData) {
                    sawFetchFailure = YES;
                    continue;
                }
                NSString *shaText = [[NSString alloc] initWithData:shaData encoding:NSUTF8StringEncoding];
                if (shaData.length == 0 || !shaText || shaText.length == 0) {
                    sawFetchFailure = YES;
                    continue;
                }
                char assetNameBuf[256];
                char assetShaBuf[65];
                if (!PRRelFindAssetInSha256Sums(shaText.UTF8String,
                                                "-arm64.zip",
                                                assetNameBuf,
                                                sizeof(assetNameBuf),
                                                assetShaBuf,
                                                sizeof(assetShaBuf))) {
                    continue;
                }
                NSString *assetName = [NSString stringWithUTF8String:assetNameBuf];
                if (![assetName hasPrefix:@"iNIX-Parity-Runner-"] || ![assetName hasSuffix:@"-arm64.zip"]) {
                    continue;
                }
                NSString *dlURLStr = [NSString stringWithFormat:@"https://github.com/DynacomSolutions/iNIX/releases/download/%@/%@", tag, assetName];
                NSURL *dlURL = [NSURL URLWithString:dlURLStr];
                if (!dlURL || ![self isAllowedDownloadURL:dlURL]) {
                    sawFetchFailure = YES;
                    continue;
                }
                PRUpdateRelease *rel = [[PRUpdateRelease alloc] init];
                rel.tagName = tag;
                rel.version = ver;
                rel.zipDownloadURL = dlURL;
                rel.checksumsDownloadURL = shaURL;
                rel.releasePageURL = [NSURL URLWithString:[NSString stringWithFormat:@"https://github.com/DynacomSolutions/iNIX/releases/tag/%@", tag]];
                dispatch_async(dispatch_get_main_queue(), ^{ completion(rel, nil); });
                return;
            }
            if (sawFetchFailure) {
                [self checkForUpdatesViaAPIWithCurrentVersion:currentVersion completion:completion];
                return;
            }
            dispatch_async(dispatch_get_main_queue(), ^{ completion(nil, nil); });
        });
    }];
    [task resume];
}

+ (NSString *)shellScriptToSwapBundleAtPath:(NSString *)targetAppPath
                              withStagedApp:(NSString *)stagedAppPath
                                  parentPID:(pid_t)parentPID
                                 cleanupDir:(NSString *)cleanupDir {
    NSString *qTarget = PRShellSingleQuote(targetAppPath);
    NSString *qStaged = PRShellSingleQuote(stagedAppPath);
    NSString *qBackup = PRShellSingleQuote([targetAppPath stringByAppendingString:@".inix-old"]);
    NSString *qCleanup = PRShellSingleQuote(cleanupDir);
    return [NSString stringWithFormat:
            @"set -eu\n"
            @"PARENT_PID=%d\n"
            @"target=%@\n"
            @"staged=%@\n"
            @"backup=%@\n"
            @"cleanup=%@\n"
            @"i=0\n"
            @"while kill -0 \"$PARENT_PID\" 2>/dev/null && [ \"$i\" -lt 100 ]; do\n"
            @"  sleep 0.1\n"
            @"  i=$((i + 1))\n"
            @"done\n"
            @"if kill -0 \"$PARENT_PID\" 2>/dev/null; then\n"
            @"  rm -rf \"$cleanup\"\n"
            @"  exit 1\n"
            @"fi\n"
            @"rm -rf \"$backup\"\n"
            @"if mv \"$target\" \"$backup\" && mv \"$staged\" \"$target\"; then\n"
            @"  rm -rf \"$backup\" \"$cleanup\"\n"
            @"  /usr/bin/open -n \"$target\"\n"
            @"else\n"
            @"  if [ -e \"$backup\" ]; then\n"
            @"    rm -rf \"$target\" && mv \"$backup\" \"$target\" || true\n"
            @"  fi\n"
            @"  rm -rf \"$cleanup\"\n"
            @"  /usr/bin/open -n \"$target\" || true\n"
            @"  exit 1\n"
            @"fi\n",
            (int)parentPID, qTarget, qStaged, qBackup, qCleanup];
}

+ (BOOL)downloadURL:(NSURL *)url
             toPath:(NSString *)destPath
            session:(NSURLSession *)session
              error:(NSError **)error {
    if (![self isAllowedDownloadURL:url]) {
        if (error) *error = PRUpdateError(20, @"Blocked download from disallowed URL host or scheme.");
        return NO;
    }

    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    __block NSURL *tempLocation = nil;
    __block NSURLResponse *resp = nil;
    __block NSError *dlErr = nil;

    NSURLSessionDownloadTask *task = [session downloadTaskWithURL:url
                                                completionHandler:^(NSURL *location, NSURLResponse *response, NSError *err) {
        if (location) {
            NSFileManager *fm = [NSFileManager defaultManager];
            [fm removeItemAtPath:destPath error:nil];
            NSError *mvErr = nil;
            if ([fm moveItemAtURL:location toURL:[NSURL fileURLWithPath:destPath] error:&mvErr]) {
                tempLocation = [NSURL fileURLWithPath:destPath];
            } else {
                dlErr = mvErr;
            }
        }
        resp = response;
        if (!dlErr) dlErr = err;
        dispatch_semaphore_signal(sem);
    }];
    [task resume];
    dispatch_semaphore_wait(sem, DISPATCH_TIME_FOREVER);

    if (dlErr || !tempLocation) {
        if (error) *error = dlErr ?: PRUpdateError(21, @"Download failed.");
        return NO;
    }
    NSHTTPURLResponse *http = [resp isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)resp : nil;
    if (!http || http.statusCode < 200 || http.statusCode >= 300) {
        if (error) *error = PRUpdateError(22, [NSString stringWithFormat:@"Download returned HTTP %ld.", (long)(http ? http.statusCode : 0)]);
        return NO;
    }
    return YES;
}

+ (void)downloadVerifyAndInstallRelease:(PRUpdateRelease *)release
                               progress:(void (^ _Nullable)(PRUpdateState state, NSString *detail))progress
                             completion:(void (^)(BOOL success, NSError * _Nullable error))completion {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        void (^report)(PRUpdateState, NSString *) = ^(PRUpdateState st, NSString *detail) {
            if (progress) {
                dispatch_async(dispatch_get_main_queue(), ^{ progress(st, detail); });
            }
        };
        void (^finish)(BOOL, NSError *) = ^(BOOL ok, NSError *err) {
            dispatch_async(dispatch_get_main_queue(), ^{ completion(ok, err); });
        };

        NSString *targetApp = [[NSBundle mainBundle] bundlePath];
        NSError *precheckErr = nil;
        if (!PRIsTargetBundleReplaceable(targetApp, &precheckErr)) {
            finish(NO, precheckErr);
            return;
        }

        NSString *expectedID = [[NSBundle mainBundle] bundleIdentifier];
        if (!PRIsSafeBundleID(expectedID ?: @"")) {
            finish(NO, PRUpdateError(28, @"Running app bundle identifier is missing or invalid."));
            return;
        }

        NSString *teamID = PRCurrentAppTeamIdentifier(&precheckErr);
        if (!teamID) {
            finish(NO, precheckErr);
            return;
        }

        if (![self isAllowedDownloadURL:release.zipDownloadURL] ||
            ![self isAllowedDownloadURL:release.checksumsDownloadURL]) {
            finish(NO, PRUpdateError(30, @"Release download URL failed host/scheme validation."));
            return;
        }

        NSString *workDir = [NSTemporaryDirectory() stringByAppendingPathComponent:
                             [NSString stringWithFormat:@"inix-parity-update-%@", [NSUUID UUID].UUIDString]];
        NSError *fsErr = nil;
        if (!PRCreatePrivateDirectory(workDir, &fsErr)) {
            finish(NO, fsErr ?: PRUpdateError(31, @"Unable to create private temp directory."));
            return;
        }

        PRSafeRedirectDelegate *redirectDelegate = [[PRSafeRedirectDelegate alloc] init];
        redirectDelegate.apiMode = NO;
        NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
        cfg.timeoutIntervalForRequest = 30.0;
        cfg.timeoutIntervalForResource = 300.0;
        NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg delegate:redirectDelegate delegateQueue:nil];

        NSString *shaPath = [workDir stringByAppendingPathComponent:@"SHA256SUMS"];
        NSString *zipName = release.zipDownloadURL.lastPathComponent ?: @"update.zip";
        NSString *zipPath = [workDir stringByAppendingPathComponent:zipName];

        report(PRUpdateStateDownloading, zipName);
        NSError *dlErr = nil;
        if (![self downloadURL:release.checksumsDownloadURL toPath:shaPath session:session error:&dlErr]) {
            [session invalidateAndCancel];
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, dlErr);
            return;
        }
        if (![self downloadURL:release.zipDownloadURL toPath:zipPath session:session error:&dlErr]) {
            [session invalidateAndCancel];
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, dlErr);
            return;
        }
        [session finishTasksAndInvalidate];

        NSString *shaText = [NSString stringWithContentsOfFile:shaPath encoding:NSUTF8StringEncoding error:&fsErr];
        NSString *expectedSHA = [self expectedSHA256ForAssetName:zipName inChecksumsText:shaText ?: @""];
        if (expectedSHA.length != 64) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(32, @"Downloaded SHA256SUMS does not contain an entry for the update archive."));
            return;
        }

        NSString *actualSHA = [self sha256HexForFileAtPath:zipPath error:&fsErr];
        if (![actualSHA isEqualToString:expectedSHA]) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(33, @"SHA-256 verification failed for downloaded update archive."));
            return;
        }

        report(PRUpdateStateInstalling, @"Verifying signature and Gatekeeper assessment…");
        NSString *stageDir = [workDir stringByAppendingPathComponent:@"stage"];
        if (!PRCreatePrivateDirectory(stageDir, &fsErr)) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, fsErr);
            return;
        }

        NSString *toolOut = nil;
        NSString *toolErr = nil;
        int rc = 0;
        if (!PRRunTool(@"/usr/bin/ditto", @[@"-x", @"-k", zipPath, stageDir], &toolOut, &toolErr, &rc)) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(34, [NSString stringWithFormat:@"Failed to extract update archive: %@", toolErr ?: @""]));
            return;
        }

        NSArray<NSString *> *entries = [[NSFileManager defaultManager] contentsOfDirectoryAtPath:stageDir error:&fsErr];
        NSString *stagedApp = nil;
        for (NSString *entry in entries) {
            if ([entry hasSuffix:@".app"]) {
                stagedApp = [stageDir stringByAppendingPathComponent:entry];
                break;
            }
        }
        if (!stagedApp || !PRIsRealDirectoryNotSymlink(stagedApp)) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(35, @"Update archive did not contain a valid .app bundle directory."));
            return;
        }

        // Verify bundle identifier matches the running app.
        NSBundle *stagedBundle = [NSBundle bundleWithPath:stagedApp];
        NSString *stagedID = [stagedBundle bundleIdentifier];
        if (!stagedID || ![stagedID isEqualToString:expectedID]) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(36, [NSString stringWithFormat:
                @"Update bundle identifier mismatch (expected %@, got %@).", expectedID, stagedID ?: @"(none)"]));
            return;
        }

        // Verify extracted Info.plist version matches the release tag and is strictly newer.
        NSDictionary *stagedInfo = [stagedBundle infoDictionary];
        NSString *stagedShort = [stagedInfo[@"CFBundleShortVersionString"] isKindOfClass:[NSString class]]
            ? (NSString *)stagedInfo[@"CFBundleShortVersionString"]
            : @"";
        NSString *stagedBuild = [stagedInfo[@"CFBundleVersion"] isKindOfClass:[NSString class]]
            ? (NSString *)stagedInfo[@"CFBundleVersion"]
            : @"";
        PRAppVersion *stagedVer = [PRAppVersion parseVersionString:stagedShort buildString:stagedBuild];
        PRAppVersion *currentVer = [PRAppVersion currentBundleVersion];
        if (!stagedVer || [stagedVer compare:currentVer] != NSOrderedDescending) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(46, @"Extracted app version is not newer than the currently running version."));
            return;
        }
        if (stagedVer.major != release.version.major ||
            stagedVer.minor != release.version.minor ||
            stagedVer.patch != release.version.patch ||
            (release.version.build > 0 && stagedVer.build != release.version.build)) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(47, @"Extracted app version does not match the selected release tag."));
            return;
        }

        // Verify code signature pinned to the running app's bundle ID and Team ID, plus Gatekeeper.
        NSString *requirement = [NSString stringWithFormat:
            @"-R=anchor apple generic and identifier \"%@\" and certificate leaf[subject.OU] = \"%@\"",
            expectedID, teamID];
        if (!PRRunTool(@"/usr/bin/codesign",
                       @[@"--verify", @"--deep", @"--strict", requirement, stagedApp],
                       &toolOut, &toolErr, &rc)) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(37, [NSString stringWithFormat:@"codesign verification failed: %@", toolErr ?: @""]));
            return;
        }
        if (!PRRunTool(@"/usr/sbin/spctl", @[@"--assess", @"--type", @"execute", stagedApp], &toolOut, &toolErr, &rc)) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, PRUpdateError(38, [NSString stringWithFormat:@"Gatekeeper assessment failed: %@", toolErr ?: @""]));
            return;
        }

        NSString *script = [self shellScriptToSwapBundleAtPath:targetApp
                                                 withStagedApp:stagedApp
                                                     parentPID:getpid()
                                                    cleanupDir:workDir];

        NSTask *helper = [[NSTask alloc] init];
        helper.executableURL = [NSURL fileURLWithPath:@"/bin/sh"];
        helper.arguments = @[@"-c", script];
        NSError *spawnErr = nil;
        if (![helper launchAndReturnError:&spawnErr]) {
            [[NSFileManager defaultManager] removeItemAtPath:workDir error:nil];
            finish(NO, spawnErr ?: PRUpdateError(39, @"Failed to launch update installer helper."));
            return;
        }

        finish(YES, nil);
        dispatch_async(dispatch_get_main_queue(), ^{
            [NSApp terminate:nil];
        });
    });
}

@end
