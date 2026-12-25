//
// FXOrderSoupIntent.m
//
// This file was automatically generated and should not be edited.
//

#import "FXOrderSoupIntent.h"

#if __has_include(<Intents/Intents.h>) && !TARGET_OS_TV

@implementation FXOrderSoupIntent

@dynamic soup, quantity, size, note;

@end

@interface FXOrderSoupIntentResponse ()

@property (readwrite, NS_NONATOMIC_IOSONLY) FXOrderSoupIntentResponseCode code;

@end

@implementation FXOrderSoupIntentResponse

@synthesize code = _code;

@dynamic soup, minutes;

- (instancetype)initWithCode:(FXOrderSoupIntentResponseCode)code userActivity:(nullable NSUserActivity *)userActivity {
    self = [super init];
    if (self) {
        _code = code;
        self.userActivity = userActivity;
    }
    return self;
}

+ (instancetype)successIntentResponseWithSoup:(FXSoup *)soup minutes:(NSNumber *)minutes {
    FXOrderSoupIntentResponse *intentResponse = [[FXOrderSoupIntentResponse alloc] initWithCode:FXOrderSoupIntentResponseCodeSuccess userActivity:nil];
    intentResponse.soup = soup;
    intentResponse.minutes = minutes;
    return intentResponse;
}

+ (instancetype)soldOutIntentResponseWithSoup:(FXSoup *)soup {
    FXOrderSoupIntentResponse *intentResponse = [[FXOrderSoupIntentResponse alloc] initWithCode:FXOrderSoupIntentResponseCodeSoldOut userActivity:nil];
    intentResponse.soup = soup;
    return intentResponse;
}

@end

@implementation FXOrderSoupQuantityResolutionResult

+ (instancetype)unsupportedForReason:(FXOrderSoupQuantityUnsupportedReason)reason {
    return [super unsupportedWithReason:reason];
}

@end

#endif
