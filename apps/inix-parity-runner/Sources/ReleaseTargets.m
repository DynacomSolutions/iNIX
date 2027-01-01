#import "ParityRunner.h"
#import "ReleaseTargetsLogic.h"
#import <sys/stat.h>

static NSString *const kPRReleaseTargetsErrorDomain = @"dev.inix.parity-runner.release-targets";
static NSString *const kPRDefaultReleasesFeed = @"https://github.com/DynacomSolutions/iNIX/releases.atom";
static NSString *const kPRDefaultReleasesAPI = @"https://api.github.com/repos/DynacomSolutions/iNIX/releases?per_page=20";
static const unsigned long long kPRMaxReleaseAssetBytes = 512ULL * 1024ULL * 1024ULL;
static const unsigned long long kPRMaxChecksumsBytes = 1024ULL * 1024ULL;
static const unsigned long long kPRMaxAtomFeedBytes = 2ULL * 1024ULL * 1024ULL;
static const unsigned long long kPRMaxAPIResponseBytes = 4ULL * 1024ULL * 1024ULL;
static const NSUInteger kPRMaxAtomTags = 64;

static BOOL PRRelIsRegularFileNoSymlink(NSString *path) {
    if (path.length == 0) return NO;
    struct stat st;
    if (lstat(path.fileSystemRepresentation, &st) != 0) return NO;
    return S_ISREG(st.st_mode) && !S_ISLNK(st.st_mode);
}

static BOOL PRRelChmodRegularFileNoSymlink(NSString *path, mode_t mode) {
    if (!PRRelIsRegularFileNoSymlink(path)) return NO;
    return chmod(path.fileSystemRepresentation, mode) == 0;
}

static NSError *PRRelError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:kPRReleaseTargetsErrorDomain
                               code:code
                           userInfo:@{ NSLocalizedDescriptionKey: message ?: @"Release target error" }];
}

static BOOL PRRelEnsurePrivateDir(NSString *path, NSError **error) {
    if (path.length == 0) {
        if (error) *error = PRRelError(1, @"Cache directory path is empty.");
        return NO;
    }
    NSFileManager *fm = [NSFileManager defaultManager];
    struct stat preStat;
    if (lstat(path.fileSystemRepresentation, &preStat) == 0) {
        if (S_ISLNK(preStat.st_mode) || !S_ISDIR(preStat.st_mode)) {
            if (error) *error = PRRelError(3, @"Cache directory is invalid or a symlink.");
            return NO;
        }
    } else {
        NSDictionary *attrs = @{ NSFilePosixPermissions: @(0700) };
        if (![fm createDirectoryAtPath:path withIntermediateDirectories:YES attributes:attrs error:error]) {
            return NO;
        }
    }
    // N4: verify lstat (real directory, never a symlink) BEFORE calling chmod.
    struct stat st;
    if (lstat(path.fileSystemRepresentation, &st) != 0 || !S_ISDIR(st.st_mode) || S_ISLNK(st.st_mode)) {
        if (error) *error = PRRelError(3, @"Cache directory is invalid or a symlink.");
        return NO;
    }
    if (chmod(path.fileSystemRepresentation, 0700) != 0) {
        if (error) {
            *error = PRRelError(2, [NSString stringWithFormat:@"Unable to set 0700 permissions on cache directory: %@", path]);
        }
        return NO;
    }
    return YES;
}

@interface PRReleaseRedirectDelegate : NSObject <NSURLSessionTaskDelegate>
@property (assign, nonatomic) BOOL apiMode;
@property (assign, nonatomic) BOOL feedMode;
@end

@implementation PRReleaseRedirectDelegate
- (void)URLSession:(NSURLSession *)session
              task:(NSURLSessionTask *)task
willPerformHTTPRedirection:(NSHTTPURLResponse *)response
        newRequest:(NSURLRequest *)request
 completionHandler:(void (^)(NSURLRequest * _Nullable))completionHandler {
    (void)session;
    (void)task;
    (void)response;
    const char *urlC = request.URL.absoluteString.UTF8String;
    BOOL allowed = NO;
    if (urlC) {
        if (self.feedMode) {
            allowed = (PRRelIsAllowedGitHubFeedURL(urlC) != 0);
        } else {
            allowed = self.apiMode
                ? (PRRelIsAllowedGitHubAPIURL(urlC) != 0)
                : (PRRelIsAllowedRedirectURL(urlC) != 0);
        }
    }
    completionHandler(allowed ? request : nil);
}
@end

@implementation PRReleaseTargetSpec
@end

@implementation PRTargetItem
@end

@implementation PRReleaseTargetsManager

+ (nullable NSDictionary<NSString *, id> *)loadBundledCatalogDictionary {
    NSBundle *bundle = [NSBundle mainBundle];
    NSString *path = [bundle pathForResource:@"release-targets" ofType:@"json"];
    if (path.length == 0) {
        path = [bundle.resourcePath stringByAppendingPathComponent:@"release-targets.json"];
    }
    if (path.length == 0 || ![[NSFileManager defaultManager] fileExistsAtPath:path]) {
        return nil;
    }
    NSData *data = [NSData dataWithContentsOfFile:path];
    if (!data) return nil;
    id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    return [obj isKindOfClass:[NSDictionary class]] ? (NSDictionary<NSString *, id> *)obj : nil;
}

+ (nullable NSURL *)bundledReleasesFeedURL {
    NSDictionary<NSString *, id> *catalog = [self loadBundledCatalogDictionary];
    NSString *feedStr = [catalog[@"feedUrl"] isKindOfClass:[NSString class]] ? (NSString *)catalog[@"feedUrl"] : kPRDefaultReleasesFeed;
    if (!PRRelIsAllowedGitHubFeedURL(feedStr.UTF8String)) {
        return [NSURL URLWithString:kPRDefaultReleasesFeed];
    }
    return [NSURL URLWithString:feedStr];
}

+ (nullable NSURL *)bundledReleasesAPIURL {
    NSDictionary<NSString *, id> *catalog = [self loadBundledCatalogDictionary];
    NSString *apiStr = [catalog[@"apiUrl"] isKindOfClass:[NSString class]] ? (NSString *)catalog[@"apiUrl"] : kPRDefaultReleasesAPI;
    if (!PRRelIsAllowedGitHubAPIURL(apiStr.UTF8String)) {
        return [NSURL URLWithString:kPRDefaultReleasesAPI];
    }
    return [NSURL URLWithString:apiStr];
}

+ (NSArray<PRReleaseTargetSpec *> *)loadBundledSpecs {
    NSDictionary<NSString *, id> *catalog = [self loadBundledCatalogDictionary];
    NSArray *rawTargets = [catalog[@"targets"] isKindOfClass:[NSArray class]] ? (NSArray *)catalog[@"targets"] : nil;
    if (!rawTargets) return @[];

    NSMutableArray<PRReleaseTargetSpec *> *specs = [NSMutableArray array];
    for (id obj in rawTargets) {
        if (![obj isKindOfClass:[NSDictionary class]]) continue;
        NSDictionary *dict = (NSDictionary *)obj;
        NSString *tid = [dict[@"id"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"id"] : @"";
        NSString *name = [dict[@"name"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"name"] : tid;
        NSString *tagPrefix = [dict[@"tagPrefix"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"tagPrefix"] : @"";
        NSString *assetSuffix = [dict[@"assetSuffix"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"assetSuffix"] : @"";
        NSString *kind = [dict[@"kind"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"kind"] : @"";

        if (tid.length == 0 || tagPrefix.length == 0 || assetSuffix.length == 0) continue;
        if (!PRRelIsAllowedKind(kind.UTF8String)) continue;

        PRReleaseTargetSpec *spec = [[PRReleaseTargetSpec alloc] init];
        spec.targetID = tid;
        spec.name = name;
        spec.tagPrefix = tagPrefix;
        spec.assetSuffix = assetSuffix;
        spec.kind = kind;
        spec.autoSelect = [dict[@"autoSelect"] isKindOfClass:[NSNumber class]] ? [dict[@"autoSelect"] boolValue] : YES;
        spec.verifySha256Sums = [dict[@"verifySha256Sums"] isKindOfClass:[NSNumber class]] ? [dict[@"verifySha256Sums"] boolValue] : YES;
        [specs addObject:spec];
    }
    return specs;
}

+ (nullable NSString *)cacheRootDirectory {
    NSArray<NSString *> *caches = NSSearchPathForDirectoriesInDomains(NSCachesDirectory, NSUserDomainMask, YES);
    NSString *base = caches.firstObject;
    if (base.length == 0) return nil;
    return [base stringByAppendingPathComponent:@"dev.inix.parity-runner/release-targets"];
}

+ (nullable NSString *)cacheDirectoryForTag:(NSString *)tag error:(NSError **)error {
    if (!PRRelIsSafeTagName(tag.UTF8String)) {
        if (error) *error = PRRelError(4, @"Release tag name failed safety validation.");
        return nil;
    }
    NSString *root = [self cacheRootDirectory];
    if (root.length == 0) {
        if (error) *error = PRRelError(5, @"Unable to resolve user Caches directory.");
        return nil;
    }
    if (!PRRelEnsurePrivateDir(root, error)) return nil;
    NSString *tagDir = [root stringByAppendingPathComponent:tag];
    if (!PRRelEnsurePrivateDir(tagDir, error)) return nil;
    return tagDir;
}

+ (NSArray<PRTargetItem *> *)matchSpecs:(NSArray<PRReleaseTargetSpec *> *)specs
                          inReleaseJSON:(id)jsonObject
                                  error:(NSError **)error {
    if (![jsonObject isKindOfClass:[NSArray class]]) {
        if (error) *error = PRRelError(6, @"Unexpected GitHub Releases API response format.");
        return @[];
    }
    NSArray *releases = (NSArray *)jsonObject;
    NSMutableArray<PRTargetItem *> *matched = [NSMutableArray array];

    for (PRReleaseTargetSpec *spec in specs) {
        PRTargetItem *found = nil;
        for (id entry in releases) {
            if (![entry isKindOfClass:[NSDictionary class]]) continue;
            NSDictionary *dict = (NSDictionary *)entry;
            if ([dict[@"draft"] boolValue] || [dict[@"prerelease"] boolValue]) continue;

            NSString *tag = [dict[@"tag_name"] isKindOfClass:[NSString class]] ? (NSString *)dict[@"tag_name"] : @"";
            if (!PRRelIsSafeTagName(tag.UTF8String)) continue;
            if (![tag hasPrefix:spec.tagPrefix]) continue;

            NSArray *assets = [dict[@"assets"] isKindOfClass:[NSArray class]] ? (NSArray *)dict[@"assets"] : nil;
            if (!assets) continue;

            NSURL *assetURL = nil;
            NSString *assetName = nil;
            NSURL *shaURL = nil;
            for (id assetObj in assets) {
                if (![assetObj isKindOfClass:[NSDictionary class]]) continue;
                NSDictionary *asset = (NSDictionary *)assetObj;
                NSString *name = [asset[@"name"] isKindOfClass:[NSString class]] ? (NSString *)asset[@"name"] : @"";
                NSString *dlStr = [asset[@"browser_download_url"] isKindOfClass:[NSString class]]
                    ? (NSString *)asset[@"browser_download_url"]
                    : @"";
                if (!PRRelIsSafeAssetFilename(name.UTF8String)) continue;
                if (!PRRelIsAllowedDownloadURL(dlStr.UTF8String)) continue;
                NSURL *dlURL = [NSURL URLWithString:dlStr];
                if (!dlURL) continue;

                if ([name isEqualToString:@"SHA256SUMS"]) {
                    shaURL = dlURL;
                } else if (!assetURL && PRRelAssetMatchesTarget(tag.UTF8String,
                                                                spec.tagPrefix.UTF8String,
                                                                name.UTF8String,
                                                                spec.assetSuffix.UTF8String)) {
                    assetURL = dlURL;
                    assetName = name;
                }
            }

            if (!assetURL || !assetName) continue;
            if (spec.verifySha256Sums && !shaURL) continue;

            found = [[PRTargetItem alloc] init];
            found.targetID = spec.targetID;
            found.displayName = [NSString stringWithFormat:@"%@ (%@)", spec.name, tag];
            found.kind = spec.kind;
            found.source = PRTargetSourceGitHubRelease;
            found.selected = spec.autoSelect;
            found.tagName = tag;
            found.assetName = assetName;
            found.downloadURL = assetURL;
            found.checksumsURL = shaURL;
            found.verifySha256Sums = spec.verifySha256Sums;
            found.status = PRTargetStatusRemote;

            NSString *cacheRoot = [self cacheRootDirectory];
            if (cacheRoot.length > 0) {
                NSString *cachedPath = [[cacheRoot stringByAppendingPathComponent:tag] stringByAppendingPathComponent:assetName];
                if (PRRelIsRegularFileNoSymlink(cachedPath)) {
                    found.localPath = cachedPath;
                    found.status = PRTargetStatusCached;
                }
            }
            break;
        }
        if (found) {
            [matched addObject:found];
        }
    }

    [matched sortUsingComparator:^NSComparisonResult(PRTargetItem *a, PRTargetItem *b) {
        int ra = PRRelTargetSortRank(a.kind.UTF8String);
        int rb = PRRelTargetSortRank(b.kind.UTF8String);
        if (ra != rb) return ra < rb ? NSOrderedAscending : NSOrderedDescending;
        return [a.displayName localizedStandardCompare:b.displayName];
    }];
    return matched;
}

+ (void)syncReleaseTargetsViaAPIWithSpecs:(NSArray<PRReleaseTargetSpec *> *)specs
                               completion:(void (^)(NSArray<PRTargetItem *> *items,
                                                    NSError * _Nullable error))completion {
    NSURL *apiURL = [self bundledReleasesAPIURL];
    if (!apiURL || !PRRelIsAllowedGitHubAPIURL(apiURL.absoluteString.UTF8String)) {
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(@[], PRRelError(7, @"GitHub Releases API URL failed host allow-list validation."));
        });
        return;
    }

    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:apiURL
                                                       cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                   timeoutInterval:20.0];
    [req setValue:@"application/vnd.github+json" forHTTPHeaderField:@"Accept"];
    [req setValue:@"iNIX-Parity-Runner-ReleaseTargets" forHTTPHeaderField:@"User-Agent"];

    PRReleaseRedirectDelegate *delegate = [[PRReleaseRedirectDelegate alloc] init];
    delegate.apiMode = YES;
    NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    cfg.timeoutIntervalForRequest = 20.0;
    cfg.timeoutIntervalForResource = 30.0;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg delegate:delegate delegateQueue:nil];

    NSURLSessionDataTask *task = [session dataTaskWithRequest:req
                                            completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        [session finishTasksAndInvalidate];
        if (error) {
            dispatch_async(dispatch_get_main_queue(), ^{ completion(@[], error); });
            return;
        }
        NSHTTPURLResponse *http = [response isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)response : nil;
        if (!http || http.statusCode < 200 || http.statusCode >= 300) {
            NSInteger code = http ? http.statusCode : 0;
            NSString *msg = (code == 403 || code == 429)
                ? [NSString stringWithFormat:@"GitHub Releases API returned HTTP %ld (rate limit exceeded; try again later).", (long)code]
                : [NSString stringWithFormat:@"GitHub Releases API returned HTTP %ld.", (long)code];
            NSError *httpErr = PRRelError(9, msg);
            dispatch_async(dispatch_get_main_queue(), ^{ completion(@[], httpErr); });
            return;
        }
        if ((http.expectedContentLength > 0 && (unsigned long long)http.expectedContentLength > kPRMaxAPIResponseBytes) ||
            data.length > kPRMaxAPIResponseBytes) {
            NSError *sizeErr = PRRelError(13, @"GitHub Releases API response exceeded size limit.");
            dispatch_async(dispatch_get_main_queue(), ^{ completion(@[], sizeErr); });
            return;
        }
        NSError *jsonErr = nil;
        id jsonObj = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:&jsonErr] : nil;
        if (!jsonObj) {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(@[], jsonErr ?: PRRelError(10, @"Unable to parse GitHub Releases API JSON."));
            });
            return;
        }
        NSError *matchErr = nil;
        NSArray<PRTargetItem *> *items = [self matchSpecs:specs inReleaseJSON:jsonObj error:&matchErr];
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(items, matchErr);
        });
    }];
    [task resume];
}

+ (void)syncReleaseTargetsWithCompletion:(void (^)(NSArray<PRTargetItem *> *items,
                                                   NSError * _Nullable error))completion {
    NSArray<PRReleaseTargetSpec *> *specs = [self loadBundledSpecs];
    if (specs.count == 0) {
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(@[], PRRelError(8, @"No bundled release target definitions found."));
        });
        return;
    }

    NSURL *feedURL = [self bundledReleasesFeedURL];
    if (!feedURL || !PRRelIsAllowedGitHubFeedURL(feedURL.absoluteString.UTF8String)) {
        [self syncReleaseTargetsViaAPIWithSpecs:specs completion:completion];
        return;
    }

    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:feedURL
                                                       cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                   timeoutInterval:20.0];
    [req setValue:@"application/atom+xml, application/xml;q=0.9, */*;q=0.8" forHTTPHeaderField:@"Accept"];
    [req setValue:@"iNIX-Parity-Runner" forHTTPHeaderField:@"User-Agent"];

    PRReleaseRedirectDelegate *delegate = [[PRReleaseRedirectDelegate alloc] init];
    delegate.feedMode = YES;
    NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    cfg.timeoutIntervalForRequest = 20.0;
    cfg.timeoutIntervalForResource = 30.0;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg delegate:delegate delegateQueue:nil];

    NSURLSessionDataTask *task = [session dataTaskWithRequest:req
                                            completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        [session finishTasksAndInvalidate];
        NSHTTPURLResponse *http = [response isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)response : nil;
        if (error || !http || http.statusCode < 200 || http.statusCode >= 300 || !data ||
            (http.expectedContentLength > 0 && (unsigned long long)http.expectedContentLength > kPRMaxAtomFeedBytes) ||
            data.length > kPRMaxAtomFeedBytes) {
            [self syncReleaseTargetsViaAPIWithSpecs:specs completion:completion];
            return;
        }
        NSString *xml = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
        if (!xml || xml.length == 0) {
            [self syncReleaseTargetsViaAPIWithSpecs:specs completion:completion];
            return;
        }

        char tags[kPRMaxAtomTags][129];
        int tagCount = PRRelExtractAtomReleaseTags(xml.UTF8String, &tags[0][0], sizeof(tags[0]), kPRMaxAtomTags);
        if (tagCount == 0) {
            [self syncReleaseTargetsViaAPIWithSpecs:specs completion:completion];
            return;
        }
        NSMutableArray<NSString *> *tagList = [NSMutableArray arrayWithCapacity:(NSUInteger)tagCount];
        for (int i = 0; i < tagCount; i++) {
            NSString *t = [NSString stringWithUTF8String:tags[i]];
            if (t.length > 0) [tagList addObject:t];
        }

        // Fetch SHA256SUMS once per unique matched tag and build PRTargetItem entries.
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            NSMutableDictionary<NSString *, NSString *> *sumsCache = [NSMutableDictionary dictionary];
            NSMutableSet<NSString *> *failedTags = [NSMutableSet set];
            NSMutableArray<PRTargetItem *> *matched = [NSMutableArray array];
            NSString *cacheRoot = [self cacheRootDirectory];

            for (PRReleaseTargetSpec *spec in specs) {
                NSString *matchedTag = nil;
                for (NSString *tag in tagList) {
                    if (![tag hasPrefix:spec.tagPrefix]) continue;
                    // Reject prerelease tags across all streams and enforce strict stable shape for parity-runner.
                    if (PRRelIsPrereleaseTag(tag.UTF8String)) continue;
                    if ([spec.tagPrefix isEqualToString:@"inix-parity-runner-v"] &&
                        !PRRelIsStableParityRunnerTag(tag.UTF8String)) {
                        continue;
                    }
                    matchedTag = tag;
                    break;
                }
                if (!matchedTag) continue;
                if ([failedTags containsObject:matchedTag]) continue;

                NSString *shaURLStr = [NSString stringWithFormat:@"https://github.com/DynacomSolutions/iNIX/releases/download/%@/SHA256SUMS", matchedTag];
                if (!PRRelIsAllowedDownloadURL(shaURLStr.UTF8String)) {
                    [failedTags addObject:matchedTag];
                    continue;
                }
                NSURL *shaURL = [NSURL URLWithString:shaURLStr];
                if (!shaURL) {
                    [failedTags addObject:matchedTag];
                    continue;
                }

                NSString *shaText = sumsCache[matchedTag];
                if (!shaText) {
                    NSError *dlErr = nil;
                    NSData *shaData = [self downloadSmallDataSynchronously:shaURL
                                                                  maxBytes:kPRMaxChecksumsBytes
                                                                     error:&dlErr];
                    shaText = shaData ? [[NSString alloc] initWithData:shaData encoding:NSUTF8StringEncoding] : nil;
                    if (!shaText || shaText.length == 0) {
                        [failedTags addObject:matchedTag];
                        continue;
                    }
                    sumsCache[matchedTag] = shaText;
                }

                char assetNameBuf[256];
                char assetShaBuf[65];
                if (!PRRelFindAssetInSha256Sums(shaText.UTF8String,
                                                spec.assetSuffix.UTF8String,
                                                assetNameBuf,
                                                sizeof(assetNameBuf),
                                                assetShaBuf,
                                                sizeof(assetShaBuf))) {
                    continue;
                }

                NSString *assetName = [NSString stringWithUTF8String:assetNameBuf];
                NSString *dlURLStr = [NSString stringWithFormat:@"https://github.com/DynacomSolutions/iNIX/releases/download/%@/%@", matchedTag, assetName];
                if (!PRRelIsAllowedDownloadURL(dlURLStr.UTF8String)) continue;
                NSURL *dlURL = [NSURL URLWithString:dlURLStr];
                if (!dlURL) continue;

                PRTargetItem *found = [[PRTargetItem alloc] init];
                found.targetID = spec.targetID;
                found.displayName = [NSString stringWithFormat:@"%@ (%@)", spec.name, matchedTag];
                found.kind = spec.kind;
                found.source = PRTargetSourceGitHubRelease;
                found.selected = spec.autoSelect;
                found.tagName = matchedTag;
                found.assetName = assetName;
                found.downloadURL = dlURL;
                found.checksumsURL = shaURL;
                found.verifySha256Sums = spec.verifySha256Sums;
                found.status = PRTargetStatusRemote;

                if (cacheRoot.length > 0) {
                    NSString *cachedPath = [[cacheRoot stringByAppendingPathComponent:matchedTag] stringByAppendingPathComponent:assetName];
                    if (PRRelIsRegularFileNoSymlink(cachedPath)) {
                        found.localPath = cachedPath;
                        found.status = PRTargetStatusCached;
                    }
                }
                [matched addObject:found];
            }

            if (failedTags.count > 0 || matched.count == 0) {
                [self syncReleaseTargetsViaAPIWithSpecs:specs completion:completion];
                return;
            }

            [matched sortUsingComparator:^NSComparisonResult(PRTargetItem *a, PRTargetItem *b) {
                int ra = PRRelTargetSortRank(a.kind.UTF8String);
                int rb = PRRelTargetSortRank(b.kind.UTF8String);
                if (ra != rb) return ra < rb ? NSOrderedAscending : NSOrderedDescending;
                return [a.displayName localizedStandardCompare:b.displayName];
            }];

            dispatch_async(dispatch_get_main_queue(), ^{
                completion(matched, nil);
            });
        });
    }];
    [task resume];
}

+ (nullable NSData *)downloadSmallDataSynchronously:(NSURL *)url
                                           maxBytes:(unsigned long long)maxBytes
                                              error:(NSError **)error {
    if (!url || !PRRelIsAllowedDownloadURL(url.absoluteString.UTF8String)) {
        if (error) *error = PRRelError(11, @"Refusing to fetch URL outside GitHub release allow-list.");
        return nil;
    }
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url
                                                       cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                   timeoutInterval:20.0];
    [req setValue:@"iNIX-Parity-Runner-ReleaseTargets" forHTTPHeaderField:@"User-Agent"];

    PRReleaseRedirectDelegate *delegate = [[PRReleaseRedirectDelegate alloc] init];
    delegate.apiMode = NO;
    NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    cfg.timeoutIntervalForRequest = 20.0;
    cfg.timeoutIntervalForResource = 30.0;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg delegate:delegate delegateQueue:nil];

    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    __block NSData *outData = nil;
    __block NSError *outErr = nil;

    NSURLSessionDataTask *task = [session dataTaskWithRequest:req
                                            completionHandler:^(NSData *data, NSURLResponse *response, NSError *err) {
        [session finishTasksAndInvalidate];
        if (err) {
            outErr = err;
        } else {
            NSHTTPURLResponse *http = [response isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)response : nil;
            if (!http || http.statusCode < 200 || http.statusCode >= 300) {
                outErr = PRRelError(12, [NSString stringWithFormat:@"Download returned HTTP %ld.", (long)(http ? http.statusCode : 0)]);
            } else if ((http.expectedContentLength > 0 && (unsigned long long)http.expectedContentLength > maxBytes) ||
                       data.length > maxBytes) {
                outErr = PRRelError(13, @"Downloaded checksum file exceeded size limit.");
            } else {
                outData = data;
            }
        }
        dispatch_semaphore_signal(sem);
    }];
    [task resume];
    dispatch_semaphore_wait(sem, DISPATCH_TIME_FOREVER);

    if (!outData && error) *error = outErr ?: PRRelError(14, @"Empty response downloading SHA256SUMS.");
    return outData;
}

+ (BOOL)downloadFileSynchronously:(NSURL *)url
                           toPath:(NSString *)destPath
                         maxBytes:(unsigned long long)maxBytes
                            error:(NSError **)error {
    if (!url || !PRRelIsAllowedDownloadURL(url.absoluteString.UTF8String)) {
        if (error) *error = PRRelError(15, @"Refusing to download release asset outside GitHub release allow-list.");
        return NO;
    }
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url
                                                       cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                   timeoutInterval:60.0];
    [req setValue:@"iNIX-Parity-Runner-ReleaseTargets" forHTTPHeaderField:@"User-Agent"];

    PRReleaseRedirectDelegate *delegate = [[PRReleaseRedirectDelegate alloc] init];
    delegate.apiMode = NO;
    NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    cfg.timeoutIntervalForRequest = 30.0;
    cfg.timeoutIntervalForResource = 300.0;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg delegate:delegate delegateQueue:nil];

    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    __block BOOL ok = NO;
    __block NSError *outErr = nil;

    NSURLSessionDownloadTask *task = [session downloadTaskWithRequest:req
                                                    completionHandler:^(NSURL *location, NSURLResponse *response, NSError *err) {
        [session finishTasksAndInvalidate];
        if (err) {
            outErr = err;
        } else {
            NSHTTPURLResponse *http = [response isKindOfClass:[NSHTTPURLResponse class]] ? (NSHTTPURLResponse *)response : nil;
            if (!http || http.statusCode < 200 || http.statusCode >= 300 || !location) {
                outErr = PRRelError(16, [NSString stringWithFormat:@"Asset download returned HTTP %ld.", (long)(http ? http.statusCode : 0)]);
            } else if (http.expectedContentLength > 0 && (unsigned long long)http.expectedContentLength > maxBytes) {
                outErr = PRRelError(17, @"Release asset Content-Length exceeds 512 MiB cap.");
            } else {
                NSFileManager *fm = [NSFileManager defaultManager];
                struct stat tmpStat;
                if (lstat(location.path.fileSystemRepresentation, &tmpStat) != 0 ||
                    !S_ISREG(tmpStat.st_mode) || S_ISLNK(tmpStat.st_mode)) {
                    outErr = PRRelError(17, @"Downloaded temp file is not a regular file.");
                } else {
                    unsigned long long size = (unsigned long long)tmpStat.st_size;
                    if (size == 0 || size > maxBytes) {
                        outErr = PRRelError(17, @"Downloaded release asset size is invalid or exceeds 512 MiB cap.");
                    } else {
                        [fm removeItemAtPath:destPath error:nil];
                        ok = [fm moveItemAtURL:location toURL:[NSURL fileURLWithPath:destPath] error:&outErr];
                        if (ok && !PRRelChmodRegularFileNoSymlink(destPath, 0600)) {
                            [fm removeItemAtPath:destPath error:nil];
                            ok = NO;
                            outErr = PRRelError(18, @"Refusing to chmod non-regular downloaded file.");
                        }
                    }
                }
            }
        }
        dispatch_semaphore_signal(sem);
    }];
    [task resume];
    dispatch_semaphore_wait(sem, DISPATCH_TIME_FOREVER);

    if (!ok && error) *error = outErr ?: PRRelError(18, @"Failed to save downloaded release asset.");
    return ok;
}

+ (void)downloadAndVerifyTarget:(PRTargetItem *)item
                       progress:(void (^ _Nullable)(NSString *detail))progress
                     completion:(void (^)(BOOL success,
                                          NSString * _Nullable localPath,
                                          NSError * _Nullable error))completion {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        if (!item || item.source != PRTargetSourceGitHubRelease) {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(NO, nil, PRRelError(19, @"Target item is not a remote GitHub Release target."));
            });
            return;
        }
        if (!PRRelIsSafeTagName(item.tagName.UTF8String) || !PRRelIsSafeAssetFilename(item.assetName.UTF8String)) {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(NO, nil, PRRelError(20, @"Release target tag or asset name failed validation."));
            });
            return;
        }

        NSError *err = nil;
        NSString *tagDir = [self cacheDirectoryForTag:item.tagName error:&err];
        if (!tagDir) {
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, err); });
            return;
        }
        NSString *destPath = [tagDir stringByAppendingPathComponent:item.assetName];
        NSString *tmpPath = [destPath stringByAppendingString:@".part"];
        NSString *expectedSHA = item.expectedSHA256;

        if (item.verifySha256Sums) {
            if (progress) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    progress([NSString stringWithFormat:@"SHA256SUMS (%@)", item.tagName]);
                });
            }
            if (!item.checksumsURL) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    completion(NO, nil, PRRelError(21, @"Missing SHA256SUMS URL for release target."));
                });
                return;
            }
            NSData *shaData = [self downloadSmallDataSynchronously:item.checksumsURL
                                                          maxBytes:kPRMaxChecksumsBytes
                                                             error:&err];
            if (!shaData) {
                dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, err); });
                return;
            }
            NSString *shaText = [[NSString alloc] initWithData:shaData encoding:NSUTF8StringEncoding];
            char hexBuf[65];
            if (!shaText || !PRRelFindSHA256InChecksumsText(shaText.UTF8String, item.assetName.UTF8String, hexBuf)) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    completion(NO, nil, PRRelError(22, [NSString stringWithFormat:@"Asset %@ not found in SHA256SUMS.", item.assetName]));
                });
                return;
            }
            expectedSHA = [NSString stringWithUTF8String:hexBuf];
            NSString *shaCopy = [expectedSHA copy];
            dispatch_async(dispatch_get_main_queue(), ^{
                item.expectedSHA256 = shaCopy;
            });
        }

        // B3: Reuse cached file ONLY if it is a regular non-symlink file AND its SHA-256 still matches expectedSHA.
        NSFileManager *fm = [NSFileManager defaultManager];
        struct stat cacheStat;
        if (lstat(destPath.fileSystemRepresentation, &cacheStat) == 0) {
            if (!S_ISREG(cacheStat.st_mode) || S_ISLNK(cacheStat.st_mode)) {
                [fm removeItemAtPath:destPath error:nil];
                NSError *symErr = PRRelError(24, [NSString stringWithFormat:@"Refusing symlink or non-regular cached file for %@.", item.assetName]);
                dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, symErr); });
                return;
            }
            if (expectedSHA.length == 64) {
                NSString *actual = [PRUpdateChecker sha256HexForFileAtPath:destPath error:nil];
                if ([actual.lowercaseString isEqualToString:expectedSHA.lowercaseString]) {
                    dispatch_async(dispatch_get_main_queue(), ^{
                        item.localPath = destPath;
                        item.status = PRTargetStatusCached;
                        item.errorMessage = nil;
                        completion(YES, destPath, nil);
                    });
                    return;
                }
            } else if (!item.verifySha256Sums) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    item.localPath = destPath;
                    item.status = PRTargetStatusCached;
                    item.errorMessage = nil;
                    completion(YES, destPath, nil);
                });
                return;
            }
        }

        if (progress) {
            dispatch_async(dispatch_get_main_queue(), ^{
                progress(item.assetName);
            });
        }
        if (![self downloadFileSynchronously:item.downloadURL toPath:tmpPath maxBytes:kPRMaxReleaseAssetBytes error:&err]) {
            [fm removeItemAtPath:tmpPath error:nil];
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, err); });
            return;
        }

        if (item.verifySha256Sums || expectedSHA.length == 64) {
            if (!PRRelIsRegularFileNoSymlink(tmpPath)) {
                [fm removeItemAtPath:tmpPath error:nil];
                NSError *symErr = PRRelError(24, [NSString stringWithFormat:@"Refusing symlink or non-regular downloaded file for %@.", item.assetName]);
                dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, symErr); });
                return;
            }
            NSString *actual = [PRUpdateChecker sha256HexForFileAtPath:tmpPath error:&err];
            if (actual.length != 64 || ![actual.lowercaseString isEqualToString:expectedSHA.lowercaseString]) {
                [fm removeItemAtPath:tmpPath error:nil];
                NSError *mismatch = err ?: PRRelError(23, [NSString stringWithFormat:@"SHA-256 mismatch for %@.", item.assetName]);
                dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, mismatch); });
                return;
            }
        }

        [fm removeItemAtPath:destPath error:nil];
        if (![fm moveItemAtPath:tmpPath toPath:destPath error:&err]) {
            [fm removeItemAtPath:tmpPath error:nil];
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, err); });
            return;
        }
        if (!PRRelChmodRegularFileNoSymlink(destPath, 0600)) {
            [fm removeItemAtPath:destPath error:nil];
            NSError *symErr = PRRelError(24, [NSString stringWithFormat:@"Refusing to chmod non-regular file for %@.", item.assetName]);
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO, nil, symErr); });
            return;
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            item.localPath = destPath;
            item.status = PRTargetStatusCached;
            item.errorMessage = nil;
            completion(YES, destPath, nil);
        });
    });
}

+ (void)ensureSelectedRemoteTargetsDownloaded:(NSArray<PRTargetItem *> *)items
                                     progress:(void (^ _Nullable)(NSString *detail))progress
                                   completion:(void (^)(NSArray<PRTargetItem *> *failedItems,
                                                        NSError * _Nullable firstError))completion {
    NSMutableArray<PRTargetItem *> *pending = [NSMutableArray array];
    for (PRTargetItem *item in items) {
        if (!item.selected || item.source != PRTargetSourceGitHubRelease) continue;
        // B3: ALWAYS route every selected release target through downloadAndVerifyTarget:
        // so cached files are lstat-checked and re-hashed against SHA256SUMS.
        [pending addObject:item];
    }
    if (pending.count == 0) {
        dispatch_async(dispatch_get_main_queue(), ^{ completion(@[], nil); });
        return;
    }

    NSMutableArray<PRTargetItem *> *failed = [NSMutableArray array];
    __block NSError *firstErr = nil;
    __block NSUInteger index = 0;

    // B1: retain the recursive block strongly until the final item finishes;
    // snapshot completion/failed/firstErr to locals BEFORE dropping step = nil.
    __block void (^step)(void) = nil;
    step = ^{
        if (index >= pending.count) {
            void (^done)(NSArray<PRTargetItem *> *, NSError *) = completion;
            NSArray<PRTargetItem *> *f = [failed copy];
            NSError *e = firstErr;
            step = nil;
            if (done) done(f, e);
            return;
        }
        PRTargetItem *current = pending[index++];
        current.status = PRTargetStatusDownloading;
        [self downloadAndVerifyTarget:current progress:progress completion:^(BOOL success, NSString *localPath, NSError *error) {
            if (!success) {
                current.status = PRTargetStatusError;
                current.errorMessage = error.localizedDescription ?: @"Download failed";
                [failed addObject:current];
                if (!firstErr) firstErr = error;
            } else {
                current.localPath = localPath;
                current.status = PRTargetStatusCached;
                current.errorMessage = nil;
            }
            if (step) step();
        }];
    };
    step();
}

@end
