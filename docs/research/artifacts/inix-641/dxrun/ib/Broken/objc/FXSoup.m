//
// FXSoup.m
//
// This file was automatically generated and should not be edited.
//

#import "FXSoup.h"

#if __has_include(<Intents/Intents.h>) && !TARGET_OS_TV

@implementation FXSoup

@dynamic price;

@end

@implementation FXSoupResolutionResult

+ (instancetype)successWithResolvedSoup:(FXSoup *)resolvedObject {
    return [super successWithResolvedObject:resolvedObject];
}

+ (instancetype)disambiguationWithSoupsToDisambiguate:(NSArray<FXSoup *> *)objectsToDisambiguate {
    return [super disambiguationWithObjectsToDisambiguate:objectsToDisambiguate];
}

+ (instancetype)confirmationRequiredWithSoupToConfirm:(FXSoup *)objectToConfirm {
    return [super confirmationRequiredWithObjectToConfirm:objectToConfirm];
}

+ (BOOL)supportsSecureCoding {
    return YES;
}

@end

#endif
