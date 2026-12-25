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
        puts("simbridge accessibility self-test passed");
    }
}
