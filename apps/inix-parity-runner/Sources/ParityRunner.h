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

@interface PRRunner : NSObject
+ (NSArray<PRCheckResult *> *)defaultChecks;
+ (NSDictionary<NSString *, id> *)collectHostMetadata;
+ (PRCheckResult *)runCheckWithID:(NSString *)checkID
                       targetPath:(nullable NSString *)targetPath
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
