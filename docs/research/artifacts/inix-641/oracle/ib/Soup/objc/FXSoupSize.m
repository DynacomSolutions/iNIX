//
// FXSoupSize.m
//
// This file was automatically generated and should not be edited.
//

#import "FXSoupSize.h"

#if __has_include(<Intents/Intents.h>) && !TARGET_OS_TV

@implementation FXSoupSizeResolutionResult

+ (instancetype)successWithResolvedSoupSize:(FXSoupSize)resolvedValue {
    return [super successWithResolvedValue:resolvedValue];
}

+ (instancetype)confirmationRequiredWithSoupSizeToConfirm:(FXSoupSize)valueToConfirm {
    return [super confirmationRequiredWithValueToConfirm:valueToConfirm];
}

@end

#endif
