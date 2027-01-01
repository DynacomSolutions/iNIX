#import <AppKit/AppKit.h>
#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, PRLanguage) {
    PRLanguageEnGB = 0,
    PRLanguageTh = 1,
};

typedef NS_ENUM(NSInteger, PRCheckStatus) {
    PRCheckStatusPending = 0,
    PRCheckStatusRunning,
    PRCheckStatusPass,
    PRCheckStatusWarn,
    PRCheckStatusPartial,
    PRCheckStatusNeedsHardware,
    PRCheckStatusFail,
    PRCheckStatusSkipped,
};

@interface PRLocalizer : NSObject
+ (NSString *)codeForLanguage:(PRLanguage)language;
+ (NSString *)displayNameForLanguage:(PRLanguage)language;
+ (NSString *)text:(NSString *)key language:(PRLanguage)language;
+ (NSImage *)flagImageForLanguage:(PRLanguage)language size:(NSSize)size;
+ (NSString *)statusLabel:(PRCheckStatus)status language:(PRLanguage)language;
+ (NSString *)statusKey:(PRCheckStatus)status;
@end

@interface PRCheckResult : NSObject
@property (copy, nonatomic) NSString *checkID;
@property (copy, nonatomic) NSString *titleKey;
@property (copy, nonatomic) NSString *summaryKey;
@property (copy, nonatomic, nullable) NSString *summaryDetail;
@property (assign, nonatomic) PRCheckStatus status;
@property (copy, nonatomic) NSString *diagnostics;
@property (assign, nonatomic) double durationSeconds;
@property (assign, nonatomic) double durationMs;
@property (copy, nonatomic, nullable) NSString *sha256;
@property (copy, nonatomic, nullable) NSDictionary<NSString *, id> *metadata;
@property (assign, nonatomic) BOOL expanded;

- (instancetype)initWithID:(NSString *)checkID titleKey:(NSString *)titleKey summaryKey:(NSString *)summaryKey;
- (NSDictionary<NSString *, id> *)toDictionaryForLanguage:(PRLanguage)language;
@end

typedef NS_ENUM(NSInteger, PRTargetSource) {
    PRTargetSourceLocal = 0,
    PRTargetSourceGitHubRelease = 1,
};

typedef NS_ENUM(NSInteger, PRTargetStatus) {
    PRTargetStatusReady = 0,
    PRTargetStatusRemote,
    PRTargetStatusDownloading,
    PRTargetStatusCached,
    PRTargetStatusNotFound,
    PRTargetStatusError,
};

@interface PRReleaseTargetSpec : NSObject
@property (copy, nonatomic) NSString *targetID;
@property (copy, nonatomic) NSString *name;
@property (copy, nonatomic) NSString *tagPrefix;
@property (copy, nonatomic) NSString *assetSuffix;
@property (copy, nonatomic) NSString *kind;
@property (assign, nonatomic) BOOL autoSelect;
@property (assign, nonatomic) BOOL verifySha256Sums;
@end

@interface PRTargetItem : NSObject
@property (copy, nonatomic) NSString *targetID;
@property (copy, nonatomic) NSString *displayName;
@property (copy, nonatomic) NSString *kind;
@property (assign, nonatomic) PRTargetSource source;
@property (assign, nonatomic) PRTargetStatus status;
@property (assign, nonatomic) BOOL selected;
@property (copy, nonatomic, nullable) NSString *localPath;
@property (copy, nonatomic, nullable) NSString *tagName;
@property (copy, nonatomic, nullable) NSString *assetName;
@property (copy, nonatomic, nullable) NSURL *downloadURL;
@property (copy, nonatomic, nullable) NSURL *checksumsURL;
@property (copy, nonatomic, nullable) NSString *expectedSHA256;
@property (copy, nonatomic, nullable) NSString *errorMessage;
@property (assign, nonatomic) BOOL verifySha256Sums;
@end

@interface PRReleaseTargetsManager : NSObject
+ (NSArray<PRReleaseTargetSpec *> *)loadBundledSpecs;
+ (nullable NSURL *)bundledReleasesFeedURL;
+ (nullable NSURL *)bundledReleasesAPIURL;
+ (nullable NSString *)cacheRootDirectory;
+ (nullable NSString *)cacheDirectoryForTag:(NSString *)tag error:(NSError * _Nullable * _Nullable)error;
+ (NSArray<PRTargetItem *> *)matchSpecs:(NSArray<PRReleaseTargetSpec *> *)specs
                          inReleaseJSON:(id)jsonObject
                                  error:(NSError * _Nullable * _Nullable)error;
+ (void)syncReleaseTargetsWithCompletion:(void (^)(NSArray<PRTargetItem *> *items,
                                                   NSError * _Nullable error))completion;
+ (void)downloadAndVerifyTarget:(PRTargetItem *)item
                       progress:(void (^ _Nullable)(NSString *detail))progress
                     completion:(void (^)(BOOL success,
                                          NSString * _Nullable localPath,
                                          NSError * _Nullable error))completion;
+ (void)ensureSelectedRemoteTargetsDownloaded:(NSArray<PRTargetItem *> *)items
                                     progress:(void (^ _Nullable)(NSString *detail))progress
                                   completion:(void (^)(NSArray<PRTargetItem *> *failedItems,
                                                        NSError * _Nullable firstError))completion;
@end

@interface PRRunner : NSObject
+ (NSArray<PRCheckResult *> *)defaultChecks;
+ (NSDictionary<NSString *, id> *)collectHostMetadata;
+ (PRCheckResult *)runCheckWithID:(NSString *)checkID
                       targetPath:(nullable NSString *)targetPath
               runQuarantineProbe:(BOOL)runQuarantineProbe
                         language:(PRLanguage)language
                       windowInfo:(nullable NSDictionary<NSString *, id> *)windowInfo;
+ (PRCheckResult *)runCheckWithID:(NSString *)checkID
                      targetPaths:(nullable NSArray<NSString *> *)targetPaths
               runQuarantineProbe:(BOOL)runQuarantineProbe
                         language:(PRLanguage)language
                       windowInfo:(nullable NSDictionary<NSString *, id> *)windowInfo;
+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                             targetPath:(nullable NSString *)targetPath;
+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                             targetPath:(nullable NSString *)targetPath
                                           hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata;
+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                            targetPaths:(nullable NSArray<NSString *> *)targetPaths
                                           hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata;
+ (NSString *)renderHTMLReport:(NSDictionary<NSString *, id> *)report
                       results:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language;
+ (BOOL)writeReportFromResults:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language
                    targetPath:(nullable NSString *)targetPath
                   toDirectory:(NSString *)outputDir
                  writtenPaths:(NSMutableArray<NSString *> * _Nullable)writtenPaths
                         error:(NSError * _Nullable * _Nullable)error;
+ (BOOL)writeReportFromResults:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language
                    targetPath:(nullable NSString *)targetPath
                  hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata
                   toDirectory:(NSString *)outputDir
                  writtenPaths:(NSMutableArray<NSString *> * _Nullable)writtenPaths
                         error:(NSError * _Nullable * _Nullable)error;
+ (BOOL)writeReportFromResults:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language
                   targetPaths:(nullable NSArray<NSString *> *)targetPaths
                  hostMetadata:(nullable NSDictionary<NSString *, id> *)hostMetadata
                   toDirectory:(NSString *)outputDir
                  writtenPaths:(NSMutableArray<NSString *> * _Nullable)writtenPaths
                         error:(NSError * _Nullable * _Nullable)error;
@end

typedef NS_ENUM(NSInteger, PRUpdateState) {
    PRUpdateStateIdle = 0,
    PRUpdateStateChecking,
    PRUpdateStateUpToDate,
    PRUpdateStateUpdateAvailable,
    PRUpdateStateDownloading,
    PRUpdateStateInstalling,
    PRUpdateStateError,
};

@interface PRAppVersion : NSObject
@property (assign, nonatomic) NSInteger major;
@property (assign, nonatomic) NSInteger minor;
@property (assign, nonatomic) NSInteger patch;
@property (assign, nonatomic) NSInteger build;
@property (copy, nonatomic) NSString *rawString;

+ (nullable instancetype)parseVersionString:(NSString *)versionString
                                buildString:(nullable NSString *)buildString;
+ (instancetype)currentBundleVersion;
- (NSComparisonResult)compare:(PRAppVersion *)other;
- (NSString *)displayString;
@end

@interface PRUpdateRelease : NSObject
@property (copy, nonatomic) NSString *tagName;
@property (strong, nonatomic) PRAppVersion *version;
@property (copy, nonatomic) NSURL *zipDownloadURL;
@property (copy, nonatomic) NSURL *checksumsDownloadURL;
@property (copy, nonatomic, nullable) NSURL *releasePageURL;
@end

@interface PRUpdateChecker : NSObject
+ (NSURL *)releasesAPIURL;
+ (BOOL)isAllowedDownloadURL:(NSURL *)url;
+ (BOOL)isAllowedRedirectURL:(NSURL *)url;
+ (nullable NSString *)expectedSHA256ForAssetName:(NSString *)assetName
                                   inChecksumsText:(NSString *)checksumsText;
+ (NSString *)sha256HexForFileAtPath:(NSString *)path error:(NSError * _Nullable * _Nullable)error;
+ (nullable PRUpdateRelease *)findNewerReleaseInJSON:(id)jsonObject
                                      currentVersion:(PRAppVersion *)currentVersion
                                               error:(NSError * _Nullable * _Nullable)error;
+ (void)checkForUpdatesWithCurrentVersion:(PRAppVersion *)currentVersion
                               completion:(void (^)(PRUpdateRelease * _Nullable release,
                                                    NSError * _Nullable error))completion;
+ (void)downloadVerifyAndInstallRelease:(PRUpdateRelease *)release
                               progress:(void (^ _Nullable)(PRUpdateState state, NSString *detail))progress
                             completion:(void (^)(BOOL success, NSError * _Nullable error))completion;
+ (NSString *)shellScriptToSwapBundleAtPath:(NSString *)targetAppPath
                              withStagedApp:(NSString *)stagedAppPath
                                  parentPID:(pid_t)parentPID
                                 cleanupDir:(NSString *)cleanupDir;
@end

@interface PRAppDelegate : NSObject <NSApplicationDelegate>
@property (strong, nonatomic, nullable) NSWindow *window;
@property (assign, nonatomic) PRLanguage language;
@property (copy, nonatomic, nullable) NSString *targetPath;
@property (assign, nonatomic) BOOL runQuarantineProbe;
@property (assign, nonatomic) BOOL isRunning;
@end

NS_ASSUME_NONNULL_END
