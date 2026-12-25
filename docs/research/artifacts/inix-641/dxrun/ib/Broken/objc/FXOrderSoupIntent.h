//
// FXOrderSoupIntent.h
//
// This file was automatically generated and should not be edited.
//

#if __has_include(<Intents/Intents.h>)

#import <Intents/Intents.h>
#import "FXSoup.h"
#import "FXSoupSize.h"

NS_ASSUME_NONNULL_BEGIN

API_AVAILABLE(ios(12.0), macos(11.0), watchos(5.0)) API_UNAVAILABLE(tvos)
@interface FXOrderSoupIntent : INIntent

@property (readwrite, copy, nullable, nonatomic) FXSoup *soup;
@property (readwrite, copy, nullable, nonatomic) NSNumber *quantity;
@property (readwrite, assign, nonatomic) FXSoupSize size;
@property (readwrite, copy, nullable, nonatomic) NSString *note;

@end

@class FXOrderSoupIntentResponse;
@class FXOrderSoupQuantityResolutionResult;

/*!
 @abstract Protocol to declare support for handling a FXOrderSoupIntent. By implementing this protocol, a class can provide logic for resolving, confirming and handling the intent.
 @discussion The minimum requirement for an implementing class is that it should be able to handle the intent. The confirmation method is optional. The handling method is always called last, after confirming the intent.
 */
API_AVAILABLE(ios(12.0), macos(11.0), watchos(5.0)) API_UNAVAILABLE(tvos)
@protocol FXOrderSoupIntentHandling <NSObject>

@required

/*!
@abstract Resolution methods - Determine if this intent is ready for the next step (confirmation)
@discussion Called to make sure the app extension is capable of handling this intent in its current form. This method is for validating if the intent needs any further fleshing out.

@param  intent The input intent
@param  completion The response block contains an INIntentResolutionResult for the parameter being resolved

@see INIntentResolutionResult
*/
- (void)resolveSoupForOrderSoup:(FXOrderSoupIntent *)intent withCompletion:(void (^)(FXSoupResolutionResult *resolutionResult))completion NS_SWIFT_NAME(resolveSoup(for:with:)) API_AVAILABLE(ios(13.0), macos(11.0), watchos(6.0));

- (void)resolveQuantityForOrderSoup:(FXOrderSoupIntent *)intent withCompletion:(void (^)(FXOrderSoupQuantityResolutionResult *resolutionResult))completion NS_SWIFT_NAME(resolveQuantity(for:with:)) API_AVAILABLE(ios(13.0), macos(11.0), watchos(6.0));

- (void)resolveSizeForOrderSoup:(FXOrderSoupIntent *)intent withCompletion:(void (^)(FXSoupSizeResolutionResult *resolutionResult))completion NS_SWIFT_NAME(resolveSize(for:with:)) API_AVAILABLE(ios(13.0), macos(11.0), watchos(6.0));

- (void)resolveNoteForOrderSoup:(FXOrderSoupIntent *)intent withCompletion:(void (^)(INStringResolutionResult *resolutionResult))completion NS_SWIFT_NAME(resolveNote(for:with:)) API_AVAILABLE(ios(13.0), macos(11.0), watchos(6.0));

@optional

/*!
 @abstract Confirmation method - Validate that this intent is ready for the next step (i.e. handling)
 @discussion Called prior to asking the app to handle the intent. The app should return a response object that contains additional information about the intent, which may be relevant for the system to show the user prior to handling. If unimplemented, the system will assume the intent is valid, and will assume there is no additional information relevant to this intent.

 @param  intent The input intent
 @param  completion The response block contains a FXOrderSoupIntentResponse containing additional details about the intent that may be relevant for the system to show the user prior to handling.

 @see FXOrderSoupIntentResponse
 */
- (void)confirmOrderSoup:(FXOrderSoupIntent *)intent completion:(void (^)(FXOrderSoupIntentResponse *response))completion NS_SWIFT_NAME(confirm(intent:completion:));

/*!
 @abstract Handling method - Execute the task represented by the FXOrderSoupIntent that's passed in
 @discussion Called to actually execute the intent. The app must return a response for this intent.

 @param  intent The input intent
 @param  completion The response handling block takes a FXOrderSoupIntentResponse containing the details of the result of having executed the intent

 @see  FXOrderSoupIntentResponse
 */
- (void)handleOrderSoup:(FXOrderSoupIntent *)intent completion:(void (^)(FXOrderSoupIntentResponse *response))completion NS_SWIFT_NAME(handle(intent:completion:));

@end

/*!
 @abstract Constants indicating the state of the response.
 */
typedef NS_ENUM(NSInteger, FXOrderSoupIntentResponseCode) {
    FXOrderSoupIntentResponseCodeUnspecified = 0,
    FXOrderSoupIntentResponseCodeReady,
    FXOrderSoupIntentResponseCodeContinueInApp,
    FXOrderSoupIntentResponseCodeInProgress,
    FXOrderSoupIntentResponseCodeSuccess,
    FXOrderSoupIntentResponseCodeFailure,
    FXOrderSoupIntentResponseCodeFailureRequiringAppLaunch,
    FXOrderSoupIntentResponseCodeSoldOut = 100
} API_AVAILABLE(ios(12.0), macos(11.0), watchos(5.0)) API_UNAVAILABLE(tvos);

API_AVAILABLE(ios(12.0), macos(11.0), watchos(5.0)) API_UNAVAILABLE(tvos)
@interface FXOrderSoupIntentResponse : INIntentResponse

- (instancetype)init NS_UNAVAILABLE;

/*!
 @abstract Initializes the response object with the specified code and user activity object.
 @discussion The app extension has the option of capturing its private state as an NSUserActivity and returning it as the 'currentActivity'. If the app is launched, an NSUserActivity will be passed in with the private state. The NSUserActivity may also be used to query the app's UI extension (if provided) for a view controller representing the current intent handling state. In the case of app launch, the NSUserActivity will have its activityType set to the name of the intent. This intent object will also be available in the NSUserActivity.interaction property.

 @param  code The response code indicating your success or failure in confirming or handling the intent.
 @param  userActivity The user activity object to use when launching your app. Provide an object if you want to add information that is specific to your app. If you specify nil, the system automatically creates a user activity object for you, sets its type to the class name of the intent being handled, and fills it with an INInteraction object containing the intent and your response.
 */
- (instancetype)initWithCode:(FXOrderSoupIntentResponseCode)code userActivity:(nullable NSUserActivity *)userActivity NS_DESIGNATED_INITIALIZER;

/*!
 @abstract Initializes and returns the response object with the success code.
 */
+ (instancetype)successIntentResponseWithSoup:(FXSoup *)soup minutes:(NSNumber *)minutes NS_SWIFT_NAME(success(soup:minutes:));
/*!
 @abstract Initializes and returns the response object with the soldOut code.
 */
+ (instancetype)soldOutIntentResponseWithSoup:(FXSoup *)soup NS_SWIFT_NAME(soldOut(soup:));

@property (readwrite, copy, nullable, nonatomic) FXSoup *soup;
@property (readwrite, copy, nullable, nonatomic) NSNumber *minutes;

/*!
 @abstract The response code indicating your success or failure in confirming or handling the intent.
 */
@property (readonly, NS_NONATOMIC_IOSONLY) FXOrderSoupIntentResponseCode code;

@end

typedef NS_ENUM(NSInteger, FXOrderSoupQuantityUnsupportedReason) {
    FXOrderSoupQuantityUnsupportedReasonNegativeNumbersNotSupported = 1,
    FXOrderSoupQuantityUnsupportedReasonGreaterThanMaximumValue,
    FXOrderSoupQuantityUnsupportedReasonLessThanMinimumValue,
} API_AVAILABLE(ios(13.0), macos(11.0), watchos(6.0));

API_AVAILABLE(ios(13.0), macos(11.0), watchos(6.0))
@interface FXOrderSoupQuantityResolutionResult : INIntegerResolutionResult

+ (instancetype)unsupportedForReason:(FXOrderSoupQuantityUnsupportedReason)reason;

@end

NS_ASSUME_NONNULL_END

#endif
