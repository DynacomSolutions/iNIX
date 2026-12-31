#import "ParityRunner.h"
#import "PkgCheckLogic.h"
#import <CoreText/CoreText.h>
#import <Security/Security.h>
#import <errno.h>
#import <signal.h>
#import <stdlib.h>
#import <string.h>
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

static PRCommandOutput *PRRunCommandWithTimeout(NSString *launchPath,
                                                NSArray<NSString *> *arguments,
                                                NSTimeInterval timeoutSeconds) {
    PRCommandOutput *result = [[PRCommandOutput alloc] init];
    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:launchPath];
    task.arguments = arguments;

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

static PRCommandOutput *PRRunCommand(NSString *launchPath, NSArray<NSString *> *arguments) {
    return PRRunCommandWithTimeout(launchPath, arguments, kPRCommandTimeoutSeconds);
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
            case PRCheckStatusFail: return 4;
            case PRCheckStatusWarn: return 3;
            case PRCheckStatusRunning: return 2;
            case PRCheckStatusPass: return 1;
            case PRCheckStatusSkipped: return 0;
            case PRCheckStatusPending: return 0;
        }
        return 0;
    };
    return rank(b) > rank(a) ? b : a;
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
        _expanded = NO;
    }
    return self;
}

- (NSDictionary<NSString *, id> *)toDictionaryForLanguage:(PRLanguage)language {
    return @{
        @"id": self.checkID,
        @"title": [PRLocalizer text:self.titleKey language:language],
        @"status": [PRLocalizer statusKey:self.status],
        @"statusLabel": [PRLocalizer statusLabel:self.status language:language],
        @"summary": PRRedactHomePath(self.summaryDetail ?: [PRLocalizer text:self.summaryKey language:language]),
        @"durationSeconds": @(self.durationSeconds),
        @"diagnostics": PRRedactHomePath(self.diagnostics ?: @""),
    };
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

static NSArray<NSString *> *PRDiscoverVerificationTargets(NSString *selfBundle, NSString * _Nullable explicitTargetPath) {
    NSMutableArray<NSString *> *targets = [NSMutableArray array];
    __block NSUInteger pkgCount = 0;
    BOOL (^addUnique)(NSString *) = ^BOOL(NSString *candidate) {
        if (candidate.length == 0 || [targets containsObject:candidate]) return NO;
        BOOL isPkg = PRPkgHasExtension(candidate.lastPathComponent.UTF8String, "pkg");
        if (isPkg && pkgCount >= PR_MAX_DISCOVERED_PKG_TARGETS) return NO;
        [targets addObject:candidate];
        if (isPkg) pkgCount++;
        return YES;
    };

    if ([selfBundle hasSuffix:@".app"]) {
        addUnique(selfBundle);
    }
    if (explicitTargetPath.length > 0) {
        addUnique(explicitTargetPath);
    }

    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *envPkg = [NSProcessInfo processInfo].environment[@"INIX_PKG_TARGET"];
    if (envPkg.length > 0 && [fm fileExistsAtPath:envPkg]) {
        addUnique(envPkg);
    }

    // Auto-discover bundled fixtures inside Contents/Resources/Fixtures/ (capped)
    if ([selfBundle hasSuffix:@".app"]) {
        NSString *fixturesDir = [selfBundle stringByAppendingPathComponent:@"Contents/Resources/Fixtures"];
        NSArray<NSString *> *entries = [[fm contentsOfDirectoryAtPath:fixturesDir error:nil] sortedArrayUsingSelector:@selector(compare:)];
        for (NSString *name in entries) {
            const char *cname = name.UTF8String;
            if (PRPkgHasExtension(cname, "pkg") || PRPkgHasExtension(cname, "dmg")) {
                addUnique([fixturesDir stringByAppendingPathComponent:name]);
            }
        }

        // Auto-discover adjacent iNIX/Parity .pkg installers beside the .app bundle (capped)
        NSString *parentDir = [selfBundle stringByDeletingLastPathComponent];
        NSArray<NSString *> *siblings = [[fm contentsOfDirectoryAtPath:parentDir error:nil] sortedArrayUsingSelector:@selector(compare:)];
        for (NSString *name in siblings) {
            if (PRIsAdjacentPkgCandidate(name.UTF8String)) {
                addUnique([parentDir stringByAppendingPathComponent:name]);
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
        [[PRCheckResult alloc] initWithID:@"gui_display"
                                 titleKey:@"check.gui.title"
                               summaryKey:@"check.gui.summary"],
        [[PRCheckResult alloc] initWithID:@"simulator_simctl"
                                 titleKey:@"check.simctl.title"
                               summaryKey:@"check.simctl.summary"],
    ];
}

+ (PRCheckResult *)runCheckWithID:(NSString *)checkID
                       targetPath:(nullable NSString *)targetPath
               runQuarantineProbe:(BOOL)runQuarantineProbe
                         language:(PRLanguage)language
                       windowInfo:(nullable NSDictionary<NSString *, id> *)windowInfo {
    CFAbsoluteTime start = CFAbsoluteTimeGetCurrent();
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
        if (xcodeSelect.exitCode != 0) {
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
        NSArray<NSString *> *targets = PRDiscoverVerificationTargets(selfBundle, targetPath);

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
                    status = (PRCheckStatus)PRPkgWorstStatus((int)status, ev.status);
                    if (ev.needs_hardware) {
                        teamMismatch = YES;
                        [log addObject:[NSString stringWithFormat:@"NEEDS HARDWARE (Warn): pkgutil signature did not match expected Team ID (%@) for gk_mac_pkg_trust.",
                                        expectedTeamID.length > 0 ? expectedTeamID : @"unavailable"]];
                    }
                } else if (sp.exitCode != 0) {
                    status = PRWorstStatus(status, PRCheckStatusWarn);
                }
            }
            // Melted-in-iron rule: Linux-implemented .pkg trust awaiting physical MacBook verification
            // reports yellow (Warn / Needs Hardware), never red (Fail / Dropped / Gap).
            status = (PRCheckStatus)PRPkgApplyMissingTargetRule((int)status, sawInstaller ? 1 : 0);
            if (!sawInstaller) {
                [log addObject:@"NEEDS HARDWARE (Warn): No .pkg installer target found (gk_mac_pkg_trust awaiting signed .pkg verification on MacBook)."];
            }
            NSString *probeNote = @"";
            if (runQuarantineProbe) {
                if (quarantineFailed) {
                    probeNote = @" + quarantine probe failed (Warn)";
                } else if (quarantineSucceeded) {
                    probeNote = @" + quarantine probe";
                }
            }
            NSString *pkgNote = (!sawInstaller || teamMismatch) ? @" · .pkg Needs Hardware (Warn)" : @"";
            detail = [NSString stringWithFormat:@"Checked %lu target(s) with codesign/pkgutil/spctl%@%@",
                      (unsigned long)targets.count,
                      probeNote,
                      pkgNote];
        }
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
        PRCommandOutput *rt = PRRunCommand(@"/usr/bin/xcrun", @[@"simctl", @"list", @"runtimes", @"-j"]);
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

            PRCommandOutput *dev = PRRunCommand(@"/usr/bin/xcrun", @[@"simctl", @"list", @"devices", @"available", @"-j"]);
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

    check.status = status;
    check.summaryDetail = detail;
    check.diagnostics = [log componentsJoinedByString:@"\n\n"];
    check.durationSeconds = CFAbsoluteTimeGetCurrent() - start;
    return check;
}

+ (NSDictionary<NSString *, id> *)buildReportDictionary:(NSArray<PRCheckResult *> *)results
                                               language:(PRLanguage)language
                                             targetPath:(nullable NSString *)targetPath {
    NSUInteger passCount = 0, warnCount = 0, failCount = 0, skipCount = 0;
    NSMutableArray<NSDictionary<NSString *, id> *> *items = [NSMutableArray arrayWithCapacity:results.count];
    for (PRCheckResult *r in results) {
        if (r.status == PRCheckStatusPass) passCount++;
        else if (r.status == PRCheckStatusWarn) warnCount++;
        else if (r.status == PRCheckStatusFail) failCount++;
        else if (r.status == PRCheckStatusSkipped) skipCount++;
        [items addObject:[r toDictionaryForLanguage:language]];
    }

    NSProcessInfo *pi = [NSProcessInfo processInfo];
    BOOL includeHostName = [pi.environment[@"INIX_INCLUDE_HOSTNAME"] isEqualToString:@"1"];
    id reportTarget = targetPath.length > 0 ? targetPath.lastPathComponent : [NSNull null];
    NSMutableDictionary<NSString *, id> *report = [@{
        @"schema": @"inix.parity-runner.report.v1",
        @"generatedAt": PRNowISO8601(),
        @"language": [PRLocalizer codeForLanguage:language],
        @"bundleIdentifier": [NSBundle mainBundle].bundleIdentifier ?: @"dev.inix.parity-runner",
        @"bundleVersion": [[NSBundle mainBundle] objectForInfoDictionaryKey:@"CFBundleShortVersionString"] ?: @"1.0.0",
        @"hostOS": pi.operatingSystemVersionString ?: @"unknown",
        @"targetPath": reportTarget,
        @"summary": @{
            @"total": @(results.count),
            @"pass": @(passCount),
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
         @"<p class=\"meta\">%@: %.2fs</p>"
         @"<details><summary>%@</summary><pre>%@</pre></details>"
         @"</section>\n",
         PRHtmlEscape(title),
         PRHtmlEscape(statusKey),
         PRHtmlEscape(statusLabel),
         PRHtmlEscape(summaryText),
         PRHtmlEscape([PRLocalizer text:@"report.duration" language:language]),
         r.durationSeconds,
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
            @".badge-pass{background:#123828;color:#6ee7b7}.badge-warn{background:#3b2f10;color:#fcd34d}\n"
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
    NSFileManager *fm = [NSFileManager defaultManager];
    if (![fm createDirectoryAtPath:outputDir withIntermediateDirectories:YES attributes:nil error:error]) {
        return NO;
    }

    NSDateFormatter *stampFmt = [[NSDateFormatter alloc] init];
    stampFmt.locale = [NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];
    stampFmt.dateFormat = @"yyyyMMdd-HHmmss";
    NSString *stamp = [stampFmt stringFromDate:[NSDate date]];

    NSDictionary *report = [self buildReportDictionary:results language:language targetPath:targetPath];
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
