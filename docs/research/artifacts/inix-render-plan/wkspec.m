// Execute the validated plan from wk749_spec.py with a single WKWebView.
#import <Foundation/Foundation.h>
#import <WebKit/WebKit.h>
#import <AppKit/AppKit.h>

// Anchor navigation is the first value in WebKit's private navigation type enum.
static const NSInteger SameDocumentAnchorNavigation = 0;

static NSTimeInterval now(void) {
    return NSProcessInfo.processInfo.systemUptime;
}

static void pumpRunLoop(NSTimeInterval deadline) {
    NSDate *wake = [NSDate dateWithTimeIntervalSinceNow:MAX(0, MIN(0.05, deadline - now()))];
    [NSRunLoop.mainRunLoop runMode:NSDefaultRunLoopMode beforeDate:wake];
}

static void report(NSString *message) {
    message = [message stringByReplacingOccurrencesOfString:@"\n" withString:@"\\n"];
    message = [message stringByReplacingOccurrencesOfString:@"\r" withString:@"\\r"];
    printf("wkspec: %s\n", message.UTF8String);
    fflush(stdout);
}

static int specFailure(int status, NSString *message) {
    report([@"FAIL " stringByAppendingString:message]);
    report([NSString stringWithFormat:@"exit %d", status]);
    return status;
}

@interface SpecNavigation : NSObject <WKNavigationDelegate>
@property (nonatomic, strong) WKNavigation *pending;
@property (nonatomic, strong) NSURL *destination;
@property (nonatomic, strong) NSError *error;
@property (nonatomic) NSUInteger step;
@property (nonatomic, copy) NSString *action;
@end

@implementation SpecNavigation
- (void)webView:(WKWebView *)view didFinishNavigation:(WKNavigation *)navigation {
    if (navigation == self.pending) self.pending = nil;
}

- (void)_webView:(WKWebView *)view navigation:(WKNavigation *)navigation
    didSameDocumentNavigation:(NSInteger)navigationType {
    if (!self.pending || navigationType != SameDocumentAnchorNavigation) return;
    // WebKit can report the original document's navigation here.
    if (navigation == self.pending || [view.URL.standardizedURL isEqual:self.destination.standardizedURL]) {
        self.pending = nil;
    }
}

- (void)webView:(WKWebView *)view didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (navigation != self.pending) return;
    self.error = error;
    self.pending = nil;
}

- (void)webView:(WKWebView *)view didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self webView:view didFailNavigation:navigation withError:error];
}

- (void)webViewWebContentProcessDidTerminate:(WKWebView *)view {
    // Replaying a completed action could change the fixture state twice.
    exit(specFailure(3, [NSString stringWithFormat:@"step %lu %@: WebContent terminated",
                        (unsigned long)self.step, self.action]));
}
@end

static NSString *navigate(WKWebView *view, SpecNavigation *delegate, NSDictionary *step,
                          NSTimeInterval deadline) {
    delegate.error = nil;
    delegate.destination = nil;
    if (step[@"file"]) {
        NSURL *page = [NSURL fileURLWithPath:step[@"file"]];
        delegate.pending = [view loadFileURL:page allowingReadAccessToURL:page.URLByDeletingLastPathComponent];
    } else if (step[@"url"]) {
        NSURL *page = [NSURL URLWithString:step[@"url"]];
        if (!page) return @"invalid URL";
        delegate.destination = page;
        delegate.pending = [view loadRequest:[NSURLRequest requestWithURL:page]];
    } else {
        delegate.pending = [view loadHTMLString:step[@"html"] baseURL:nil];
    }
    if (!delegate.pending) return @"WebKit did not start navigation";
    while (delegate.pending && now() < deadline) pumpRunLoop(deadline);
    return delegate.error.localizedDescription;
}

static NSString *snapshot(WKWebView *view, NSString *path, NSTimeInterval deadline) {
    while (now() < deadline) {
        __block BOOL done = NO;
        __block NSImage *image;
        __block NSError *error;
        [view takeSnapshotWithConfiguration:nil completionHandler:^(NSImage *result, NSError *failure) {
            image = result;
            error = failure;
            done = YES;
        }];
        while (!done && now() < deadline) pumpRunLoop(deadline);
        if (now() >= deadline) break;
        if ([error.domain isEqualToString:WKErrorDomain] && error.code == WKErrorUnknown) {
            // Keep the current page and WebContent alive while the GPU warms up.
            NSTimeInterval retry = MIN(deadline, now() + 2);
            while (now() < retry) pumpRunLoop(retry);
            continue;
        }
        if (!image) return error.localizedDescription ?: @"WebKit returned no snapshot";
        CGImageRef cg = [image CGImageForProposedRect:NULL context:nil hints:nil];
        if (!cg) return @"snapshot contains no bitmap";
        NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithCGImage:cg];
        NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        if (!png) return @"cannot encode snapshot PNG";
        if (![png writeToFile:path options:NSDataWritingAtomic error:&error]) {
            return error.localizedDescription ?: @"cannot write snapshot PNG";
        }
        return nil;
    }
    return nil; // The caller reports which deadline expired.
}

static NSString *runJavaScript(WKWebView *view, NSDictionary *step, NSTimeInterval deadline,
                               NSString **result) {
    __block BOOL done = NO;
    __block id value;
    __block NSError *error;
    NSMutableDictionary *args = [step mutableCopy];
    [args removeObjectForKey:@"script"];
    [view callAsyncJavaScript:step[@"script"] arguments:@{@"step": args} inFrame:nil
               inContentWorld:WKContentWorld.pageWorld completionHandler:^(id reply, NSError *failure) {
        value = reply;
        error = failure;
        done = YES;
    }];
    while (!done && now() < deadline) pumpRunLoop(deadline);
    if (now() >= deadline) return nil;
    if (error) return error.userInfo[@"WKJavaScriptExceptionMessage"] ?: error.localizedDescription;
    if (![value isKindOfClass:NSString.class]) return @"unexpected response from WebKit";
    NSString *reply = value;
    if ([reply hasPrefix:@"error:"]) return [reply substringFromIndex:6];
    *result = reply;
    return nil;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2) {
            fprintf(stderr, "usage: wkspec SPEC-PLAN.json\n");
            return 64;
        }
        NSError *error = nil;
        NSData *data = [NSData dataWithContentsOfFile:@(argv[1]) options:0 error:&error];
        id plan = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:&error] : nil;
        if (![plan isKindOfClass:NSArray.class] || [plan count] == 0) {
            return specFailure(64, [NSString stringWithFormat:@"invalid plan: %@",
                                    error.localizedDescription ?: @"expected a non-empty array"]);
        }

        const NSTimeInterval specDeadline = now() + 210;
        WKWebView *view = [[WKWebView alloc] initWithFrame:CGRectMake(0, 0, 320, 240)
                                          configuration:[WKWebViewConfiguration new]];
        // The navigation delegate is weak. Retain it until the spec ends.
        SpecNavigation *delegate = [SpecNavigation new];
        view.navigationDelegate = delegate;

        NSUInteger index = 0;
        for (NSDictionary *step in plan) {
            @autoreleasepool {
                delegate.step = ++index;
                delegate.action = step[@"action"];
                NSString *label = [NSString stringWithFormat:@"step %lu %@", (unsigned long)index, delegate.action];
                report([@"start " stringByAppendingString:label]);
                NSInteger timeoutMs = [step[@"timeoutMs"] integerValue];
                NSTimeInterval stepDeadline = now() + timeoutMs / 1000.0;
                NSTimeInterval deadline = MIN(stepDeadline, specDeadline);
                NSString *failure = nil;
                NSString *result = nil;
                if (deadline > now()) {
                    if ([delegate.action isEqualToString:@"navigate"]) {
                        failure = navigate(view, delegate, step, deadline);
                    } else if ([delegate.action isEqualToString:@"snapshot"]) {
                        failure = snapshot(view, step[@"path"], deadline);
                    } else {
                        failure = runJavaScript(view, step, deadline, &result);
                    }
                }
                if (now() >= deadline || [result isEqualToString:@"timeout"]) {
                    NSString *limit = specDeadline <= stepDeadline && now() >= specDeadline
                        ? @"210000 ms spec limit" : [NSString stringWithFormat:@"%ld ms", (long)timeoutMs];
                    return specFailure(4, [NSString stringWithFormat:@"%@: timeout after %@", label, limit]);
                }
                if (failure) {
                    return specFailure(1, [NSString stringWithFormat:@"%@: %@", label, failure]);
                }
                if ([delegate.action isEqualToString:@"evaluate"]) {
                    report([NSString stringWithFormat:@"result %@: %@", label, result]);
                }
                report([@"pass " stringByAppendingString:label]);
            }
        }
        report(@"ok");
        return 0;
    }
}
