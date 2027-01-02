// Build with the simulator SDK and run without SpringBoard. See inix-923-ax-translator.md.
#define main simbridge_main
#import "simbridge.m"
#undef main

@interface TestTranslation : NSObject
@property int pid;
@property (copy) NSString *bridgeDelegateToken;
@end
@implementation TestTranslation
@end

@interface TestUIElement : NSObject
@property CGRect screenFrame;
@end
@implementation TestUIElement
- (CGRect)rectWithAXAttribute:(long)attribute
{
    NSCAssert(attribute == 2003, @"read the AXRuntime frame attribute");
    return self.screenFrame;
}
@end

@interface TestElement : NSObject
@property NSArray *children;
@property NSArray *accessibilityChildren;
@property BOOL isAccessibleElement;
@property (copy) NSString *label;
@property (copy) NSString *identifier;
@property (copy) NSString *axIdentifier;
@property TestUIElement *uiElement;
@property CGRect frame;
@property unsigned long long traits;
+ (id)elementWithAXUIElement:(CFTypeRef)ref;
+ (id)elementWithUIElement:(id)element;
+ (id)uiApplicationWithPid:(int)pid;
@end
@implementation TestElement
+ (id)elementWithAXUIElement:(CFTypeRef)ref { return (__bridge id)ref; }
+ (id)elementWithUIElement:(id)element { return element; }
+ (id)uiApplicationWithPid:(int)pid
{
    NSCAssert(pid == 923, @"open PID must be passed to AXRuntime");
    TestElement *app = [self new];
    app.label = @"Opened application";
    app.children = @[];
    return app;
}
@end

@interface TestInvalidAccessibilityElement : NSObject
@property NSArray *children;
@end
@implementation TestInvalidAccessibilityElement
- (id)isAccessibleElement { return [NSNull null]; }
@end

@interface TestResolver : NSObject
@property TestTranslation *translation;
@property TestElement *element;
@property NSUInteger requests;
- (id)processTranslatorRequest:(id)request;
@end
@implementation TestResolver
- (id)processTranslatorRequest:(id)request
{
    NSCAssert([request isEqual:@"front"], @"unexpected frontmost request");
    self.requests++;
    return self.translation;
}
@end

@interface TestIOSResolver : TestResolver
- (CFTypeRef)createPlatformElementFromTranslationObject:(id)translation;
@end
@implementation TestIOSResolver
- (CFTypeRef)createPlatformElementFromTranslationObject:(id)translation
{
    NSCAssert(translation == self.translation, @"wrong translation");
    return self.element ? CFBridgingRetain(self.element) : NULL;
}
@end

@interface TestTranslator : NSObject
@property (weak) AxBridgeDelegate *bridgeTokenDelegate;
@property BOOL supportsDelegateTokens;
@property TestElement *element;
@property NSUInteger macCalls;
- (id)frontmostApplicationWithDisplayId:(unsigned)display bridgeDelegateToken:(NSString *)token;
- (id)macPlatformElementFromTranslation:(TestTranslation *)translation;
@end
@implementation TestTranslator
- (id)frontmostApplicationWithDisplayId:(unsigned)display bridgeDelegateToken:(NSString *)token
{
    NSCAssert(display == 0 && token.length && self.supportsDelegateTokens, @"wrong frontmost arguments");
    id (^callback)(id) = [self.bridgeTokenDelegate accessibilityTranslationDelegateBridgeCallbackWithToken:token];
    return callback(@"front");
}
- (id)macPlatformElementFromTranslation:(TestTranslation *)translation
{
    NSCAssert(translation.bridgeDelegateToken.length, @"missing token on Mac translation");
    self.macCalls++;
    return self.element;
}
@end

int main(void)
{
    @autoreleasepool {
        TestTranslator *translator = [TestTranslator new];
        TestIOSResolver *ios = [TestIOSResolver new];
        ios.translation = [TestTranslation new];
        ios.translation.pid = 781;
        ios.element = [TestElement new];
        TestElement *slider = [TestElement new];
        slider.isAccessibleElement = YES;
        slider.label = @"Volume";
        slider.identifier = @"0";
        slider.axIdentifier = @"volume-control";
        slider.frame = (CGRect){{1, 2}, {30, 40}};
        slider.uiElement = [TestUIElement new];
        slider.uiElement.screenFrame = (CGRect){{5.5, 6}, {31.25, 42}};
        slider.traits = 0x1000;
        TestElement *container = [TestElement new];
        container.children = @[slider];
        ios.element.children = @[container];

        NSDictionary *reply = ax_snapshot(translator, ios, TestElement.class, Nil, 0);
        NSCAssert(ios.requests == 1 && translator.macCalls == 0, @"select the native iOS converter");
        NSCAssert([reply[@"platform"] isEqual:@"ios"] && [reply[@"pid"] isEqual:@781] && [reply[@"elements"] count] == 1, @"preserve pid and traverse containers");
        NSDictionary *item = [reply[@"elements"] firstObject];
        NSCAssert([item[@"label"] isEqual:@"Volume"] && [item[@"identifier"] isEqual:@"volume-control"] &&
                  ([item[@"frame"] isEqual:@[@5.5, @6, @31.25, @42]]) &&
                  [item[@"traitsMask"] isEqual:@0x1000], @"serialize the native properties");

        slider.axIdentifier = nil;
        container.children = @[ios.element, slider];
        reply = ax_snapshot(translator, ios, TestElement.class, Nil, 0);
        NSCAssert(!reply[@"error"] && [reply[@"elements"] count] == 1 &&
                  [reply[@"elements"][0][@"label"] isEqual:@"Volume"] &&
                  [reply[@"elements"][0][@"depth"] isEqual:@2], @"visit the slider once when a child points to the root");
        NSCAssert(!reply[@"elements"][0][@"identifier"], @"omit a missing accessibility identifier");

        TestInvalidAccessibilityElement *invalid = [TestInvalidAccessibilityElement new];
        invalid.children = @[slider];
        container.children = @[[NSNull null], invalid];
        reply = ax_snapshot(translator, ios, TestElement.class, Nil, 0);
        NSCAssert(!reply[@"error"] && [reply[@"elements"] count] == 1 &&
                  [reply[@"elements"][0][@"label"] isEqual:@"Volume"], @"skip null children and traverse elements with an invalid accessibility flag");

        TestResolver *mac = [TestResolver new];
        mac.translation = ios.translation;
        translator.element = [TestElement new];
        translator.element.accessibilityChildren = @[];
        reply = ax_snapshot(translator, mac, TestElement.class, Nil, 0);
        NSCAssert(mac.requests == 1 && translator.macCalls == 1 && !reply[@"error"] && !reply[@"platform"], @"fall back to the Mac converter");
        NSCAssert(!translator.bridgeTokenDelegate && !translator.supportsDelegateTokens, @"remove the per-request delegate");

        ios.element = nil;
        reply = ax_snapshot(translator, ios, TestElement.class, Nil, 0);
        NSCAssert([reply[@"error"] containsString:@"createPlatformElementFromTranslationObject:"], @"report an empty conversion");
        reply = ax_snapshot(translator, ios, TestElement.class, TestElement.class, 923);
        NSCAssert([reply[@"pid"] isEqual:@923] && [reply[@"application"][@"label"] isEqual:@"Opened application"] &&
                  [reply[@"source"] isEqual:@"AXRuntime PID fallback"], @"use the opened PID when the focus translation yields no element");
        ios.translation.pid = 0;
        reply = ax_snapshot(translator, ios, TestElement.class, Nil, 0);
        NSCAssert([reply[@"error"] containsString:@"valid PID"], @"reject an invalid PID");
        ios.translation = nil;
        reply = ax_snapshot(translator, ios, TestElement.class, Nil, 0);
        NSCAssert([reply[@"error"] containsString:@"no frontmost application"], @"report an empty translator response");
        reply = ax_snapshot(translator, ios, TestElement.class, TestElement.class, 923);
        NSCAssert([reply[@"pid"] isEqual:@923] && [reply[@"application"][@"label"] isEqual:@"Opened application"],
                  @"use the PID that FrontBoard returned when the focus query is empty");
        reply = ax_snapshot(translator, ios, TestElement.class, NSObject.class, 923);
        NSCAssert([reply[@"error"] containsString:@"uiApplicationWithPid:"], @"report an unavailable PID fallback");
        reply = ax_snapshot(translator, [NSObject new], TestElement.class, Nil, 0);
        NSCAssert([reply[@"error"] containsString:@"processTranslatorRequest:"], @"name the missing request selector");
        reply = ax_snapshot([NSObject new], ios, TestElement.class, Nil, 0);
        NSCAssert([reply[@"error"] containsString:@"frontmostApplicationWithDisplayId:"], @"name the missing frontmost selector");

        // Capped-scope traversal tests (mo-9i927c)
        ios.translation = [TestTranslation new];
        ios.translation.pid = 781;
        TestElement *settingsRoot = [TestElement new];
        settingsRoot.label = @"Settings";
        TestElement *groupA = [TestElement new];
        TestElement *rowGeneral = [TestElement new];
        rowGeneral.isAccessibleElement = YES;
        rowGeneral.label = @"General";
        rowGeneral.traits = 0x1;
        TestElement *deepItem = [TestElement new];
        deepItem.isAccessibleElement = YES;
        deepItem.label = @"About";
        deepItem.traits = 0x1;
        rowGeneral.children = @[deepItem];
        TestElement *rowWifi = [TestElement new];
        rowWifi.isAccessibleElement = YES;
        rowWifi.label = @"Wi-Fi";
        rowWifi.traits = 0x1;
        groupA.children = @[rowGeneral, rowWifi];
        settingsRoot.children = @[groupA];
        ios.element = settingsRoot;

        // Depth cap = 2 stops before deepItem (depth 3) and marks max_depth truncation
        reply = ax_snapshot_scoped(translator, ios, TestElement.class, Nil, 0, 2, 100);
        NSCAssert(!reply[@"error"] && [reply[@"elements"] count] == 2, @"depth cap 2 emits General and Wi-Fi only");
        NSCAssert([reply[@"scope"][@"truncated"] boolValue] &&
                  [reply[@"scope"][@"truncationReasons"] isEqual:@[@"max_depth"]] &&
                  [reply[@"scope"][@"maxDepth"] isEqual:@2] &&
                  [reply[@"scope"][@"maxDepthSeen"] isEqual:@2], @"depth cap records max_depth truncation");

        // Depth cap = 3 reaches deepItem with no truncation
        reply = ax_snapshot_scoped(translator, ios, TestElement.class, Nil, 0, 3, 100);
        NSCAssert(!reply[@"error"] && [reply[@"elements"] count] == 3 &&
                  ![reply[@"scope"][@"truncated"] boolValue] &&
                  [reply[@"scope"][@"truncationReasons"] count] == 0, @"depth cap 3 traverses entire tree without truncation");

        // Node cap = 2 visits groupA + rowGeneral and marks max_nodes truncation
        reply = ax_snapshot_scoped(translator, ios, TestElement.class, Nil, 0, 10, 2);
        NSCAssert(!reply[@"error"] && [reply[@"elements"] count] == 1 &&
                  [reply[@"elements"][0][@"label"] isEqual:@"General"] &&
                  [reply[@"scope"][@"truncated"] boolValue] &&
                  [reply[@"scope"][@"truncationReasons"] isEqual:@[@"max_nodes"]] &&
                  [reply[@"scope"][@"visitedNodes"] isEqual:@2], @"node cap 2 stops cleanly and reports max_nodes");

        // Invalid caps fail deterministically
        reply = ax_snapshot_scoped(translator, ios, TestElement.class, Nil, 0, 0, 10);
        NSCAssert([reply[@"error"] containsString:@"maxDepth"], @"reject maxDepth 0");
        reply = ax_snapshot_scoped(translator, ios, TestElement.class, Nil, 0, AX_HARD_MAX_DEPTH + 1, 10);
        NSCAssert([reply[@"error"] containsString:@"maxDepth"], @"reject maxDepth above hard cap");
        reply = ax_snapshot_scoped(translator, ios, TestElement.class, Nil, 0, 10, 0);
        NSCAssert([reply[@"error"] containsString:@"maxNodes"], @"reject maxNodes 0");
        reply = ax_snapshot_scoped(translator, ios, TestElement.class, Nil, 0, 10, AX_HARD_MAX_NODES + 1);
        NSCAssert([reply[@"error"] containsString:@"maxNodes"], @"reject maxNodes above hard cap");

        // Environment variable cap parsing
        int parsedVal = 0;
        NSString *parseErr = nil;
        setenv("INIX_TEST_CAP", "12", 1);
        NSCAssert(ax_parse_cap_env("INIX_TEST_CAP", 40, 64, &parsedVal, &parseErr) && parsedVal == 12, @"parse valid cap env");
        setenv("INIX_TEST_CAP", "0", 1);
        NSCAssert(!ax_parse_cap_env("INIX_TEST_CAP", 40, 64, &parsedVal, &parseErr) && parseErr.length > 0, @"reject zero cap env");
        setenv("INIX_TEST_CAP", "abc", 1);
        NSCAssert(!ax_parse_cap_env("INIX_TEST_CAP", 40, 64, &parsedVal, &parseErr), @"reject non-integer cap env");
        setenv("INIX_TEST_CAP", " 12", 1);
        NSCAssert(!ax_parse_cap_env("INIX_TEST_CAP", 40, 64, &parsedVal, &parseErr), @"reject leading whitespace cap env");
        setenv("INIX_TEST_CAP", "+12", 1);
        NSCAssert(!ax_parse_cap_env("INIX_TEST_CAP", 40, 64, &parsedVal, &parseErr), @"reject plus-prefixed cap env");
        unsetenv("INIX_TEST_CAP");

        // Manual rect standardization normalizes negative frame dimensions without CoreGraphics
        TestElement *flipped = [TestElement new];
        flipped.isAccessibleElement = YES;
        flipped.label = @"Flipped";
        flipped.frame = (CGRect){{50, 60}, {-20, -10}};
        NSDictionary *flippedEntry = ax_entry(flipped, 1, YES);
        NSCAssert([flippedEntry[@"frame"] isEqual:@[@30, @50, @20, @10]], @"standardize negative frame dimensions");

        puts("simbridge accessibility self-test passed");
    }
}
