// WebKit probe for docs/research/inix-render-plan.md: load a small HTML page in a WKWebView, report navigation callbacks,
// the WebContent process state and a JS result, for at most 120 s. Shows how far WebKit's process model gets under dxrun.
#import <Foundation/Foundation.h>
#import <WebKit/WebKit.h>
@interface D : NSObject <WKNavigationDelegate>
@end
@implementation D
- (void)webView:(WKWebView *)w didStartProvisionalNavigation:(WKNavigation *)n { printf("wk: start\n"); fflush(stdout); }
- (void)webView:(WKWebView *)w didCommitNavigation:(WKNavigation *)n { printf("wk: commit\n"); fflush(stdout); }
- (void)webView:(WKWebView *)w didFinishNavigation:(WKNavigation *)n {
    printf("wk: finish\n"); fflush(stdout);
    [w evaluateJavaScript:@"document.title + ' ' + document.body.scrollWidth" completionHandler:^(id r, NSError *e) {
        printf("wk: js %s %s\n", [[r description] UTF8String] ?: "-", e ? e.localizedDescription.UTF8String : ""); exit(0); }];
}
- (void)webView:(WKWebView *)w didFailNavigation:(WKNavigation *)n withError:(NSError *)e { printf("wk: fail %s\n", e.description.UTF8String); exit(2); }
- (void)webView:(WKWebView *)w didFailProvisionalNavigation:(WKNavigation *)n withError:(NSError *)e { printf("wk: failprov %s\n", e.description.UTF8String); exit(2); }
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)w { printf("wk: webcontent terminated\n"); exit(3); }
@end
int main(void) {
    @autoreleasepool {
        WKWebViewConfiguration *c = [WKWebViewConfiguration new];
        WKWebView *w = [[WKWebView alloc] initWithFrame:CGRectMake(0, 0, 320, 240) configuration:c];
        D *d = [D new]; w.navigationDelegate = d;
        printf("wk: created\n"); fflush(stdout);
        [w loadHTMLString:@"<html><head><title>iNIX</title></head><body style='background:#f00'>Hello</body></html>" baseURL:nil];
        printf("wk: loading\n"); fflush(stdout);
        [[NSRunLoop mainRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:120]];
        printf("wk: timeout\n");
    }
    return 4;
}
