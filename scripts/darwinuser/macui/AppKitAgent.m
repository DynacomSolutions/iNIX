// The app end of the dxrun macOS UI test channel. Only the app started by
// the test inherits the descriptor. All AppKit access stays on its main thread.
#import <AppKit/AppKit.h>
#import <fcntl.h>
#import <sys/socket.h>
#import <unistd.h>

static NSDictionary *state(void)
{
    return @{@"active": @(NSApp.active), @"pid": @(getpid()),
             @"bundle": NSBundle.mainBundle.bundleIdentifier ?: @""};
}

// Traverse the target's actual accessibility hierarchy. Resolve again on
// every operation, since a button can replace its whole subtree.
static id findElement(NSString *role, NSString *key)
{
    NSMutableArray *queue = [NSMutableArray array];
    for (NSWindow *window in NSApp.windows) {
        if (!window.visible) continue;
        [queue addObject:window];
        if (window.contentView) [queue addObject:window.contentView];
    }
    NSHashTable *seen = [NSHashTable hashTableWithOptions:NSPointerFunctionsObjectPointerPersonality];
    for (NSUInteger i = 0; i < queue.count; ++i) {
        id element = queue[i];
        if ([seen containsObject:element]) continue;
        [seen addObject:element];
        // AppKit can flatten a stack into a single accessibility child. The
        // views still carry the identifiers assigned by the application.
        if ([element isKindOfClass:NSView.class]) {
            NSView *view = element;
            if (view.hiddenOrHasHiddenAncestor) continue;
            [queue addObjectsFromArray:view.subviews];
        }
        // On macOS 27, AppKit commonly exposes an NSButtonCell or
        // NSTextFieldCell as the AX node. The identifier and action still
        // belong to the enclosing control. Preserve both halves of the pair.
        if ([element isKindOfClass:NSCell.class] && [element controlView]) {
            NSView *control = [element controlView];
            if (control.hiddenOrHasHiddenAncestor) continue;
            if ([[element accessibilityRole] isEqual:role] &&
                [[control accessibilityIdentifier] isEqual:key]) return element;
        }
        if ([element respondsToSelector:@selector(accessibilityRole)] &&
            [[element accessibilityRole] isEqual:role]) {
            if (([element respondsToSelector:@selector(accessibilityIdentifier)] &&
                 [[element accessibilityIdentifier] isEqual:key]) ||
                ([element respondsToSelector:@selector(accessibilityLabel)] &&
                 [[element accessibilityLabel] isEqual:key]) ||
                ([element respondsToSelector:@selector(accessibilityTitle)] &&
                 [[element accessibilityTitle] isEqual:key]) ||
                ([role isEqual:NSAccessibilityStaticTextRole] && [element respondsToSelector:@selector(accessibilityValue)] &&
                 [[element accessibilityValue] isEqual:key])) {
                return element;
            }
        }
        if ([element respondsToSelector:@selector(accessibilityChildren)]) {
            [queue addObjectsFromArray:[element accessibilityChildren] ?: @[]];
        }
    }
    return nil;
}

static NSDictionary *perform(NSDictionary *request)
{
    NSString *action = request[@"action"];
    if ([action isEqual:@"state"]) return state();
    if (![action isEqual:@"query"] && ![action isEqual:@"click"]) {
        return @{@"error": @"unknown UI operation"};
    }
    id element = findElement(request[@"role"], request[@"key"]);
    if (!element) return @{@"exists": @NO};
    if ([action isEqual:@"click"]) {
        id control = [element isKindOfClass:NSCell.class] ? [element controlView] : element;
        if ([control isKindOfClass:NSButton.class]) {
            NSButton *button = control;
            if (!button.enabled) return @{@"error": @"button is disabled"};
            [button performClick:nil];
        } else if (![element respondsToSelector:@selector(accessibilityPerformPress)] ||
                   ![element accessibilityPerformPress]) {
            return @{@"error": @"accessibility press failed"};
        }
        return @{@"exists": @YES};
    }
    id value = [element respondsToSelector:@selector(accessibilityValue)] ? [element accessibilityValue] : nil;
    NSString *label = [element respondsToSelector:@selector(accessibilityLabel)] ? [element accessibilityLabel] : nil;
    if (!label.length && [element respondsToSelector:@selector(accessibilityTitle)]) label = [element accessibilityTitle];
    if (!label.length && [request[@"role"] isEqual:NSAccessibilityStaticTextRole]) label = [value description];
    NSMutableDictionary *reply = [@{@"exists": @YES, @"label": label ?: @""} mutableCopy];
    if (value) reply[@"value"] = [value isKindOfClass:NSNumber.class] ? value : [value description];
    return reply;
}

// For waitForExistence observe completed AppKit event cycles. Do not sleep,
// press the control again or block the app's main thread while waiting.
static NSDictionary *waitForElement(NSDictionary *request, double timeout)
{
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSDictionary *result;
    CFRunLoopObserverRef observer = CFRunLoopObserverCreateWithHandler(NULL, kCFRunLoopBeforeWaiting, true, 0,
        ^(CFRunLoopObserverRef ref, CFRunLoopActivity activity) {
            // Invalidation releases the block and its captured semaphore.
            // Let the waiting thread remove the observer after this callback.
            if (result) return;
            NSDictionary *reply = perform(request);
            if ([reply[@"exists"] boolValue] || reply[@"error"]) {
                result = reply;
                dispatch_semaphore_signal(done);
            }
        });
    CFRunLoopAddObserver(CFRunLoopGetMain(), observer, kCFRunLoopCommonModes);
    CFRunLoopWakeUp(CFRunLoopGetMain());
    dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(timeout * NSEC_PER_SEC)));
    dispatch_sync(dispatch_get_main_queue(), ^{ CFRunLoopObserverInvalidate(observer); });
    CFRelease(observer);
    return result ?: @{@"exists": @NO};
}

static void serve(int fd)
{
    FILE *stream = fdopen(fd, "r");
    if (!stream) return;
    char *line = NULL;
    size_t cap = 0;
    ssize_t size;
    while ((size = getline(&line, &cap, stream)) > 0) {
        @autoreleasepool {
            NSData *data = [NSData dataWithBytes:line length:size];
            NSDictionary *request = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
            if (![request isKindOfClass:NSDictionary.class]) break;
            __block NSDictionary *result;
            double timeout = [request[@"timeout"] doubleValue];
            if (timeout > 0 && [request[@"action"] isEqual:@"query"]) {
                result = waitForElement(request, timeout);
            } else {
                dispatch_sync(dispatch_get_main_queue(), ^{ result = perform(request); });
            }
            NSData *reply = [NSJSONSerialization dataWithJSONObject:result options:0 error:NULL];
            if (!reply) break;
            NSUInteger sent = 0;
            while (sent < reply.length) {
                ssize_t n = write(fd, (const char *)reply.bytes + sent, reply.length - sent);
                if (n < 0 && errno == EINTR) continue;
                if (n <= 0) break;
                sent += n;
            }
            if (sent != reply.length || write(fd, "\n", 1) != 1) break;
        }
    }
    free(line);
    fclose(stream);
}

__attribute__((constructor))
static void start(void)
{
    const char *value = getenv("INIX_APPKIT_FD");
    if (!value) return;
    char *end;
    long descriptor = strtol(value, &end, 10);
    if (*end || descriptor < 3 || descriptor > INT_MAX) return;
    int fd = (int)descriptor;
    unsetenv("INIX_APPKIT_FD");
    if (fcntl(fd, F_SETFD, FD_CLOEXEC) == -1) return;
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes));
    @autoreleasepool {
        [NSNotificationCenter.defaultCenter addObserverForName:NSApplicationDidFinishLaunchingNotification
                                                       object:nil queue:nil usingBlock:^(NSNotification *note) {
            dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{ serve(fd); });
        }];
    }
}
