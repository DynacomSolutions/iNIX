/* 10.INIX-694: register an installed app with the simulator's LaunchServices, and look records up. On the Mac, installd tells lsd
 * about an app it installs; here simctl.py copies the bundle into its container and then runs this, started by the device's launchd
 * stand-in (lshost), so that it reaches the device's lsd by name. It calls LaunchServices' own client classes; lsd writes its database.
 *   lsregister register APP       -[LSApplicationWorkspace registerApplication:]
 *   lsregister lookup BUNDLE_ID   -[LSApplicationRecord initWithBundleIdentifier:allowPlaceholder:error:]
 *   lsregister all                -[LSApplicationWorkspace allInstalledApplications]
 *   lsregister self               +[LSBundleRecord bundleRecordForCurrentProcess]
 *   lsregister miinstall APP [WAIT]  the same through MobileInstallation's MobileInstallationInstall (found with dlsym; options
 *                                 {PackageType: Developer}, as libimobiledevice's installation_proxy sends them)
 *   lsregister ixinstall APP [WAIT]  the install as CoreSimulatorBridge makes it for `simctl install` (Mac oracle 43600963675):
 *                                 +[IXAppInstallCoordinator _beginInstallForURL:forPersonaUniqueString:consumeSource:options:progressBlock:
 *                                 completionWithIdentity:] with persona nil, consumeSource NO, options an MIInstallOptions from the legacy
 *                                 dictionary {IsUserInitiated: 1, PackageType: Developer}
 *   lsregister install APP [WAIT] -[LSApplicationWorkspace installApplication:withOptions:error:] with the bundle's CFBundleIdentifier
 *                                 (10.INIX-694: the install through installcoordinationd and installd, which make the app's containers);
 *                                 then the record's URL, and after WAIT seconds (default 30) whether that bundle is still there
 * Exit code 0 when the call succeeded, 1 when it did not, 2 for a usage error. */
#import <Foundation/Foundation.h>
#import <objc/message.h>
#include <dlfcn.h>
#include <spawn.h>
#include <sys/wait.h>
extern char **environ;

// Declared so that ARC sees the init family (self consumed, result retained): through a cast objc_msgSend, an init that returns
// another object than self makes ARC release the allocated one twice.
@interface NSObject (INIX694Init)
- (id)initWithLegacyOptionsDictionary:(id)dict;
- (id)initWithBundleIdentifier:(id)bundleID allowPlaceholder:(BOOL)allow error:(NSError **)error;
@end

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    @autoreleasepool {
        if (argc < 2) return 2;
        NSString *mode = @(argv[1]);
        id ws = ((id (*)(id, SEL))objc_msgSend)(NSClassFromString(@"LSApplicationWorkspace"), sel_registerName("defaultWorkspace"));
        if ([mode isEqual:@"register"] && argc > 2) {
            BOOL ok = ((BOOL (*)(id, SEL, id))objc_msgSend)(ws, sel_registerName("registerApplication:"), [NSURL fileURLWithPath:@(argv[2])]);
            printf("lsregister: register %s -> %d\n", argv[2], ok);
            return ok ? 0 : 1;
        }
        if ([mode isEqual:@"ixinstall"] && argc > 2) {
            dlopen("/System/Library/PrivateFrameworks/InstallCoordination.framework/InstallCoordination", RTLD_NOW);
            Class IX = NSClassFromString(@"IXAppInstallCoordinator");
            SEL bs = sel_registerName("_beginInstallForURL:forPersonaUniqueString:consumeSource:options:progressBlock:completionWithIdentity:");
            printf("lsregister: IXAppInstallCoordinator %s, simple installer %s\n", IX ? "yes" : "no", IX && [(id)IX respondsToSelector:bs] ? "yes" : "no");
            if (!IX || ![(id)IX respondsToSelector:bs]) return 1;
            // The options are an MIInstallOptions, not a dictionary: the simple installer sends it -installTargetType. Its description in
            // the Mac log is the legacy dictionary and "installationRequestorAuditToken: NULL".
            id opts = [[NSClassFromString(@"MIInstallOptions") alloc] initWithLegacyOptionsDictionary:
                @{ @"IsUserInitiated": @YES, @"PackageType": @"Developer" }];
            printf("lsregister: ixinstall options %s\n", opts ? [[opts description] UTF8String] : "(null)");
            if (!opts) return 1;
            dispatch_semaphore_t sem = dispatch_semaphore_create(0);
            __block BOOL ok = NO;
            ((void (*)(id, SEL, id, id, BOOL, id, id, id))objc_msgSend)((id)IX, bs, [NSURL fileURLWithPath:@(argv[2])], nil, NO,
                opts, nil, ^(id identity, NSError *err) {
                    printf("lsregister: ixinstall completion identity %s error %s\n", identity ? [[identity description] UTF8String] : "(null)",
                           err ? err.description.UTF8String : "none");
                    ok = err == nil; dispatch_semaphore_signal(sem);
                });
            if (dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 600 * NSEC_PER_SEC))) { printf("lsregister: ixinstall timeout\n"); return 1; }
            NSString *bid = [[NSDictionary dictionaryWithContentsOfFile:[@(argv[2]) stringByAppendingPathComponent:@"Info.plist"]] objectForKey:@"CFBundleIdentifier"];
            NSError *le = nil;
            id rec = bid ? [[NSClassFromString(@"LSApplicationRecord") alloc] initWithBundleIdentifier:bid allowPlaceholder:NO error:&le] : nil;
            NSURL *ru = rec ? [rec valueForKey:@"URL"] : nil;
            printf("lsregister: installed record %s %s\n", ru ? ru.path.UTF8String : "(null)", le ? le.description.UTF8String : "");
            sleep(argc > 3 ? (unsigned)atoi(argv[3]) : 30);
            BOOL there = ru && [[NSFileManager defaultManager] fileExistsAtPath:ru.path];
            printf("lsregister: installed bundle %s after the wait\n", there ? "still there" : "gone");
            if (there) {
                BOOL reg = ((BOOL (*)(id, SEL, id))objc_msgSend)(ws, sel_registerName("registerApplication:"), [ru URLByStandardizingPath]);
                printf("lsregister: register %s -> %d\n", ru.path.UTF8String, reg);
                /* the installed app's own record: its executable from the container, mode self (Mac: simctl launch ... self, run 43579508197) */
                NSString *exe = [[NSDictionary dictionaryWithContentsOfFile:[ru.path stringByAppendingPathComponent:@"Info.plist"]] objectForKey:@"CFBundleExecutable"];
                if (exe) {
                    NSString *ep = [ru.path stringByAppendingPathComponent:exe];
                    char *sa[] = { (char *)ep.fileSystemRepresentation, "self", NULL }; pid_t sp = 0; int st = 0;
                    int sr = posix_spawn(&sp, sa[0], NULL, NULL, sa, environ);
                    if (!sr) waitpid(sp, &st, 0);
                    printf("lsregister: installed app self: spawn %d, exit status 0x%x\n", sr, st);
                }
            }
            return ok && there ? 0 : 1;
        }
        if ([mode isEqual:@"miinstall"] && argc > 2) {
            void *h = dlopen("/System/Library/PrivateFrameworks/MobileInstallation.framework/MobileInstallation", RTLD_NOW);
            int (*mi)(CFStringRef, CFDictionaryRef, void *, void *) = h ? (int (*)(CFStringRef, CFDictionaryRef, void *, void *))dlsym(h, "MobileInstallationInstall") : NULL;
            printf("lsregister: MobileInstallationInstall %s\n", mi ? "found" : (h ? "missing" : dlerror()));
            if (!mi) return 1;
            int r = mi((__bridge CFStringRef)@(argv[2]), (__bridge CFDictionaryRef)@{ @"PackageType": @"Developer" }, NULL, NULL);
            printf("lsregister: miinstall %s -> %d\n", argv[2], r);
            NSString *bid = [[NSDictionary dictionaryWithContentsOfFile:[@(argv[2]) stringByAppendingPathComponent:@"Info.plist"]] objectForKey:@"CFBundleIdentifier"];
            NSError *le = nil;
            id rec = bid ? [[NSClassFromString(@"LSApplicationRecord") alloc] initWithBundleIdentifier:bid allowPlaceholder:NO error:&le] : nil;
            NSURL *ru = rec ? [rec valueForKey:@"URL"] : nil;
            printf("lsregister: installed record %s %s\n", ru ? ru.path.UTF8String : "(null)", le ? le.description.UTF8String : "");
            sleep(argc > 3 ? (unsigned)atoi(argv[3]) : 30);
            BOOL there = ru && [[NSFileManager defaultManager] fileExistsAtPath:ru.path];
            printf("lsregister: installed bundle %s after the wait\n", there ? "still there" : "gone");
            return r == 0 && there ? 0 : 1;
        }
        if ([mode isEqual:@"install"] && argc > 2) {
            NSURL *u = [NSURL fileURLWithPath:@(argv[2])];
            NSString *bid = [[NSDictionary dictionaryWithContentsOfURL:[u URLByAppendingPathComponent:@"Info.plist"]] objectForKey:@"CFBundleIdentifier"];
            NSError *e = nil;
            BOOL ok = bid && ((BOOL (*)(id, SEL, id, id, NSError **))objc_msgSend)(ws, sel_registerName("installApplication:withOptions:error:"), u,
                                                                                 @{ @"CFBundleIdentifier": bid }, &e);
            printf("lsregister: install %s (%s) -> %d %s\n", argv[2], bid ? bid.UTF8String : "no bundle id", ok, e ? e.description.UTF8String : "");
            if (!ok) return 1;
            NSError *le = nil;
            id r = [[NSClassFromString(@"LSApplicationRecord") alloc] initWithBundleIdentifier:bid allowPlaceholder:NO error:&le];
            NSURL *ru = r ? [r valueForKey:@"URL"] : nil;
            printf("lsregister: installed record %s %s\n", ru ? ru.path.UTF8String : "(null)", le ? le.description.UTF8String : "");
            sleep(argc > 3 ? (unsigned)atoi(argv[3]) : 30);
            BOOL there = ru && [[NSFileManager defaultManager] fileExistsAtPath:ru.path];
            printf("lsregister: installed bundle %s after the wait\n", there ? "still there" : "gone");
            return there ? 0 : 1;
        }
        if ([mode isEqual:@"lookup"] && argc > 2) {
            NSError *e = nil;
            id r = [[NSClassFromString(@"LSApplicationRecord") alloc] initWithBundleIdentifier:@(argv[2]) allowPlaceholder:NO error:&e];
            printf("lsregister: lookup %s -> %s %s\n", argv[2], r ? [[r description] UTF8String] : "(null)", e ? [[e description] UTF8String] : "");
            if (r) printf("lsregister: url %s\n", [[[r valueForKey:@"URL"] description] UTF8String]);
            return r ? 0 : 1;
        }
        if ([mode isEqual:@"all"]) {
            NSArray *a = ((id (*)(id, SEL))objc_msgSend)(ws, sel_registerName("allInstalledApplications"));
            printf("lsregister: %lu installed applications\n", (unsigned long)a.count);
            for (id x in a) printf("lsregister: app %s\n", [[x description] UTF8String]);
            return 0;
        }
        if ([mode isEqual:@"self"]) {
            id r = ((id (*)(id, SEL))objc_msgSend)(NSClassFromString(@"LSBundleRecord"), sel_registerName("bundleRecordForCurrentProcess"));
            printf("lsregister: current %s\n", r ? [[r description] UTF8String] : "(null)");
            return r ? 0 : 1;
        }
        return 2;
    }
}
