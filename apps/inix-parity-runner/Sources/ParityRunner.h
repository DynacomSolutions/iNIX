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
@property (assign, nonatomic) BOOL expanded;

- (instancetype)initWithID:(NSString *)checkID titleKey:(NSString *)titleKey summaryKey:(NSString *)summaryKey;
- (NSDictionary<NSString *, id> *)toDictionaryForLanguage:(PRLanguage)language;
@end

@interface PRRunner : NSObject
+ (NSArray<PRCheckResult *> *)defaultChecks;
+ (PRCheckResult *)runCheckWithID:(NSString *)checkID
                       targetPath:(nullable NSString *)targetPath
               runQuarantineProbe:(BOOL)runQuarantineProbe
                         language:(PRLanguage)language
                       windowInfo:(nullable NSDictionary<NSString *, id> *)windowInfo;
+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                             targetPath:(nullable NSString *)targetPath;
+ (NSString *)renderHTMLReport:(NSDictionary<NSString *, id> *)report
                       results:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language;
+ (BOOL)writeReportFromResults:(NSArray<PRCheckResult *> *)results
                      language:(PRLanguage)language
                    targetPath:(nullable NSString *)targetPath
                   toDirectory:(NSString *)outputDir
                  writtenPaths:(NSMutableArray<NSString *> * _Nullable)writtenPaths
                         error:(NSError * _Nullable * _Nullable)error;
@end

@interface PRAppDelegate : NSObject <NSApplicationDelegate>
@property (strong, nonatomic, nullable) NSWindow *window;
@property (assign, nonatomic) PRLanguage language;
@property (copy, nonatomic, nullable) NSString *targetPath;
@property (assign, nonatomic) BOOL runQuarantineProbe;
@property (assign, nonatomic) BOOL isRunning;
@end

NS_ASSUME_NONNULL_END
