// 10.INIX-749: load a local HTML file in a WKWebView under dxrun, as a Playwright-like WebKit spec does on the Mac.
//   wkpage PAGE.html [SNAP.png]
// Lines (stdout): wk: created, loading, start, commit, finish, `wk: js <result>` (document.title and the value a script wrote into the page), then
// `wk: snap WxH` or `wk: snap fail ...` or `wk: snap timeout` for a snapshot (written to SNAP.png when given). The snapshot is optional: after the js line
// the exit code is 0 whatever the snapshot does, unless the 210 s time limit ends the run first. If WebContent terminates or snapshots stall
// before a snapshot succeeds, wkpage reloads the page after 2 s (up to 2 times when WK749_SNAP=require) so the new WebContent can attach to
// a warm GPU process. Exit 2 on a navigation error, 3 when WebContent terminates after reloads are exhausted, 4 on the 210 s time limit.
#include <errno.h>
#include <stdlib.h>
#import <Foundation/Foundation.h>
#import <WebKit/WebKit.h>
#import <AppKit/AppKit.h>
static const char *g_png;
static BOOL snapshotRequired;
static int maxReloads = 1;
static void say(NSString *s) { printf("wk: %s\n", s.UTF8String); fflush(stdout); }
@interface D : NSObject <WKNavigationDelegate>
@property (nonatomic, strong) NSURL *pageURL;
@property (nonatomic, strong) NSTimer *snapRetryTimer;
@property (nonatomic, strong) NSTimer *snapTimeoutTimer;
@property (nonatomic, assign) int reloadsDone;
@property (nonatomic, assign) int snapGen;
@property (nonatomic, assign) BOOL snapDone;
@property (nonatomic, assign) BOOL reloading;
@end
@implementation D
- (BOOL)reloadPage:(WKWebView *)w reason:(NSString *)reason {
    if (self.reloading) return YES;
    if (self.snapDone || self.reloadsDone >= maxReloads || !self.pageURL) return NO;
    self.reloading = YES;
    self.reloadsDone++;
    self.snapGen++;
    [self.snapRetryTimer invalidate]; self.snapRetryTimer = nil;
    [self.snapTimeoutTimer invalidate]; self.snapTimeoutTimer = nil;
    say([NSString stringWithFormat:@"%@, reloading", reason]);
    NSURL *u = self.pageURL;
    [NSTimer scheduledTimerWithTimeInterval:2 repeats:NO block:^(NSTimer *t) {
        self.reloading = NO;
        [w loadFileURL:u allowingReadAccessToURL:[u URLByDeletingLastPathComponent]];
    }];
    return YES;
}
- (void)webView:(WKWebView *)w didStartProvisionalNavigation:(WKNavigation *)n {
    self.reloading = NO;
    say(@"start");
}
// 10.INIX-954: log the resolved response MIME type and apply WebKit's default response policy (allow only when WebKit can show it).
- (void)webView:(WKWebView *)w decidePolicyForNavigationResponse:(WKNavigationResponse *)r decisionHandler:(void (^)(WKNavigationResponsePolicy))h {
    say([NSString stringWithFormat:@"response mime=%@ canShow=%d url=%@", r.response.MIMEType ?: @"-", (int)r.canShowMIMEType, r.response.URL.lastPathComponent ?: @"-"]);
    h(r.canShowMIMEType ? WKNavigationResponsePolicyAllow : WKNavigationResponsePolicyCancel);
}
- (void)webView:(WKWebView *)w didCommitNavigation:(WKNavigation *)n { say(@"commit"); }
- (void)snap:(WKWebView *)w attempt:(int)attempt gen:(int)gen {
    [w takeSnapshotWithConfiguration:nil completionHandler:^(NSImage *img, NSError *err) {
        if (gen != self.snapGen) return;
        if (!img) {
            // If WebContent dies mid-snapshot, reload onto the warm GPU process instead of exiting immediately.
            BOOL terminated = [err.domain isEqualToString:WKErrorDomain] && err.code == WKErrorWebContentProcessTerminated;
            if (snapshotRequired && terminated) {
                if ([self reloadPage:w reason:@"snap webcontent terminated"]) {
                    return;
                }
                say([NSString stringWithFormat:@"snap fail %@ (%@ %ld)", err.localizedDescription ?: @"-", err.domain ?: @"-", (long)err.code]);
                exit(0);
            }
            // Keep the view and its GPU connection alive while WebKit recovers from a cold start.
            BOOL transient = [err.domain isEqualToString:WKErrorDomain] && err.code == WKErrorUnknown;
            if (attempt == 1 || (snapshotRequired && transient)) {
                say([NSString stringWithFormat:@"snap retry %@ (%@ %ld)", err.localizedDescription ?: @"-", err.domain ?: @"-", (long)err.code]);
                if (snapshotRequired && transient && attempt >= 5 && [self reloadPage:w reason:@"snap stalled"]) {
                    return;
                }
                [self.snapRetryTimer invalidate];
                self.snapRetryTimer = [NSTimer scheduledTimerWithTimeInterval:2 repeats:NO block:^(NSTimer *t) {
                    [self snap:w attempt:attempt + 1 gen:gen];
                }];
                return;
            }
            say([NSString stringWithFormat:@"snap fail %@ (%@ %ld)", err.localizedDescription ?: @"-", err.domain ?: @"-", (long)err.code]);
            exit(0);
        }
        self.snapDone = YES;
        [self.snapRetryTimer invalidate]; self.snapRetryTimer = nil;
        [self.snapTimeoutTimer invalidate]; self.snapTimeoutTimer = nil;
        NSBitmapImageRep *rep = nil;
        CGImageRef cg = [img CGImageForProposedRect:NULL context:nil hints:nil];
        if (cg) rep = [[NSBitmapImageRep alloc] initWithCGImage:cg];
        say([NSString stringWithFormat:@"snap %dx%d", (int)(rep ? rep.pixelsWide : 0), (int)(rep ? rep.pixelsHigh : 0)]);
        if (rep) {
            NSColor *c = [[rep colorAtX:rep.pixelsWide / 2 y:rep.pixelsHigh / 2] colorUsingColorSpace:NSColorSpace.sRGBColorSpace];
            say([NSString stringWithFormat:@"snap centre %d %d %d", (int)lround(c.redComponent * 255), (int)lround(c.greenComponent * 255), (int)lround(c.blueComponent * 255)]);
            if (g_png) [[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:@(g_png) atomically:YES];
        }
        exit(0);
    }];
}
- (void)webView:(WKWebView *)w didFinishNavigation:(WKNavigation *)n {
    say(@"finish");
    int gen = ++self.snapGen;
    [w evaluateJavaScript:@"document.title + ' ' + document.getElementById('o').textContent + ' ' + document.body.scrollWidth" completionHandler:^(id r, NSError *e) {
        if (gen != self.snapGen) return;
        say([NSString stringWithFormat:@"js %@ %@", [r description] ?: @"-", e ? e.localizedDescription : @""]);
        // dxrun allows up to 60 s for a WebKit stream wait. Allow time for a retry in the same process.
        [self.snapTimeoutTimer invalidate];
        self.snapTimeoutTimer = [NSTimer scheduledTimerWithTimeInterval:(snapshotRequired ? 90 : 45) repeats:NO block:^(NSTimer *t) {
            if (gen != self.snapGen) return;
            say(@"snap timeout");
            exit(0);
        }];
        [self snap:w attempt:1 gen:gen];
    }];
}
- (void)webView:(WKWebView *)w didFailNavigation:(WKNavigation *)n withError:(NSError *)e { say([NSString stringWithFormat:@"fail %@", e.description]); exit(2); }
- (void)webView:(WKWebView *)w didFailProvisionalNavigation:(WKNavigation *)n withError:(NSError *)e { say([NSString stringWithFormat:@"failprov %@", e.description]); exit(2); }
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)w {
    if ([self reloadPage:w reason:@"webcontent terminated"]) return;
    say(@"webcontent terminated");
    exit(3);
}
@end
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 2) { fprintf(stderr, "usage: wkpage PAGE.html [SNAP.png]\n"); return 64; }
        if (argc > 2) g_png = argv[2];
        snapshotRequired = [NSProcessInfo.processInfo.environment[@"WK749_SNAP"] isEqualToString:@"require"];
        maxReloads = snapshotRequired ? 2 : 1;
        NSString *reloadEnv = NSProcessInfo.processInfo.environment[@"WK749_MAX_RELOADS"];
        if (reloadEnv.length > 0) {
            const char *s = reloadEnv.UTF8String;
            char *end = NULL;
            errno = 0;
            long parsed = strtol(s, &end, 10);
            if (errno == 0 && end != s && *end == '\0' && parsed >= 0 && parsed <= 5) {
                maxReloads = (int)parsed;
            }
        }
        NSURL *page = [NSURL fileURLWithPath:@(argv[1])];
        WKWebView *w = [[WKWebView alloc] initWithFrame:CGRectMake(0, 0, 320, 240) configuration:[WKWebViewConfiguration new]];
        D *d = [D new]; d.pageURL = page; w.navigationDelegate = d;
        say(@"created");
        [w loadFileURL:page allowingReadAccessToURL:[page URLByDeletingLastPathComponent]];
        say(@"loading");
        [[NSRunLoop mainRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:210]];
        say(@"timeout");
    }
    return 4;
}
