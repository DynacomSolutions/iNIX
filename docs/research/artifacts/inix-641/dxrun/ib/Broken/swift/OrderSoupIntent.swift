//
// OrderSoupIntent.swift
//
// This file was automatically generated and should not be edited.
//

#if canImport(Intents)

import Intents

@available(iOS 12.0, macOS 11.0, watchOS 5.0, *) @available(tvOS, unavailable)
@objc(OrderSoupIntent)
public class OrderSoupIntent: INIntent {

    @NSManaged public var soup: Soup?
    @NSManaged public var quantity: NSNumber?
    @NSManaged public var size: SoupSize
    @NSManaged public var note: String?

}

/*!
 @abstract Protocol to declare support for handling a OrderSoupIntent. By implementing this protocol, a class can provide logic for resolving, confirming and handling the intent.
 @discussion The minimum requirement for an implementing class is that it should be able to handle the intent. The confirmation method is optional. The handling method is always called last, after confirming the intent.
 */
@available(iOS 12.0, macOS 11.0, watchOS 5.0, *) @available(tvOS, unavailable)
@objc(OrderSoupIntentHandling)
public protocol OrderSoupIntentHandling: NSObjectProtocol {

    /*!
     @abstract Resolution methods - Determine if this intent is ready for the next step (confirmation)
     @discussion Called to make sure the app extension is capable of handling this intent in its current form. This method is for validating if the intent needs any further fleshing out.

     @param  intent The input intent
     @param  completion The response block contains an INIntentResolutionResult for the parameter being resolved

     @see INIntentResolutionResult
     */
    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @available(*, renamed: "resolveSoup(for:)")
    @objc(resolveSoupForOrderSoup:withCompletion:)
    func resolveSoup(for intent: OrderSoupIntent, with completion: @escaping (SoupResolutionResult) -> Swift.Void)

    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @objc(resolveSoupForOrderSoup:withCompletion:)
    func resolveSoup(for intent: OrderSoupIntent) async -> SoupResolutionResult

    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @available(*, renamed: "resolveQuantity(for:)")
    @objc(resolveQuantityForOrderSoup:withCompletion:)
    func resolveQuantity(for intent: OrderSoupIntent, with completion: @escaping (OrderSoupQuantityResolutionResult) -> Swift.Void)

    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @objc(resolveQuantityForOrderSoup:withCompletion:)
    func resolveQuantity(for intent: OrderSoupIntent) async -> OrderSoupQuantityResolutionResult

    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @available(*, renamed: "resolveSize(for:)")
    @objc(resolveSizeForOrderSoup:withCompletion:)
    func resolveSize(for intent: OrderSoupIntent, with completion: @escaping (SoupSizeResolutionResult) -> Swift.Void)

    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @objc(resolveSizeForOrderSoup:withCompletion:)
    func resolveSize(for intent: OrderSoupIntent) async -> SoupSizeResolutionResult

    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @available(*, renamed: "resolveNote(for:)")
    @objc(resolveNoteForOrderSoup:withCompletion:)
    func resolveNote(for intent: OrderSoupIntent, with completion: @escaping (INStringResolutionResult) -> Swift.Void)

    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @objc(resolveNoteForOrderSoup:withCompletion:)
    func resolveNote(for intent: OrderSoupIntent) async -> INStringResolutionResult

    @available(*, renamed: "confirm(intent:)")
    @objc(confirmOrderSoup:completion:)
    optional func confirm(intent: OrderSoupIntent, completion: @escaping (OrderSoupIntentResponse) -> Swift.Void)

    /*!
     @abstract Confirmation method - Validate that this intent is ready for the next step (i.e. handling)
     @discussion Called prior to asking the app to handle the intent. The app should return a response object that contains additional information about the intent, which may be relevant for the system to show the user prior to handling. If unimplemented, the system will assume the intent is valid, and will assume there is no additional information relevant to this intent.

     @param  intent The input intent
     @param  completion The response block contains a OrderSoupIntentResponse containing additional details about the intent that may be relevant for the system to show the user prior to handling.

     @see OrderSoupIntentResponse
     */
    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @objc(confirmOrderSoup:completion:)
    optional func confirm(intent: OrderSoupIntent) async -> OrderSoupIntentResponse

    /*!
     @abstract Handling method - Execute the task represented by the OrderSoupIntent that's passed in
     @discussion Called to actually execute the intent. The app must return a response for this intent.

     @param  intent The input intent
     @param  completion The response handling block takes a OrderSoupIntentResponse containing the details of the result of having executed the intent

     @see  OrderSoupIntentResponse
     */
    @available(*, renamed: "handle(intent:)")
    @objc(handleOrderSoup:completion:)
    optional func handle(intent: OrderSoupIntent, completion: @escaping (OrderSoupIntentResponse) -> Swift.Void)
    
    @available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
    @objc(handleOrderSoup:completion:)
    optional func handle(intent: OrderSoupIntent) async -> OrderSoupIntentResponse

}

/*!
 @abstract Constants indicating the state of the response.
 */
@available(iOS 12.0, macOS 11.0, watchOS 5.0, *) @available(tvOS, unavailable)
@objc public enum OrderSoupIntentResponseCode: Int {
    case unspecified = 0
    case ready
    case continueInApp
    case inProgress
    case success
    case failure
    case failureRequiringAppLaunch
    case soldOut = 100
}

@available(iOS 12.0, macOS 11.0, watchOS 5.0, *) @available(tvOS, unavailable)
@objc(OrderSoupIntentResponse)
public class OrderSoupIntentResponse: INIntentResponse {

    @NSManaged public var soup: Soup?
    @NSManaged public var minutes: NSNumber?

    /*!
     @abstract The response code indicating your success or failure in confirming or handling the intent.
     */
    @objc public fileprivate(set) var code: OrderSoupIntentResponseCode = .unspecified

    /*!
     @abstract Initializes the response object with the specified code and user activity object.
     @discussion The app extension has the option of capturing its private state as an NSUserActivity and returning it as the 'currentActivity'. If the app is launched, an NSUserActivity will be passed in with the private state. The NSUserActivity may also be used to query the app's UI extension (if provided) for a view controller representing the current intent handling state. In the case of app launch, the NSUserActivity will have its activityType set to the name of the intent. This intent object will also be available in the NSUserActivity.interaction property.

     @param  code The response code indicating your success or failure in confirming or handling the intent.
     @param  userActivity The user activity object to use when launching your app. Provide an object if you want to add information that is specific to your app. If you specify nil, the system automatically creates a user activity object for you, sets its type to the class name of the intent being handled, and fills it with an INInteraction object containing the intent and your response.
     */
    @objc(initWithCode:userActivity:)
    public convenience init(code: OrderSoupIntentResponseCode, userActivity: NSUserActivity?) {
        self.init()
        self.code = code
        self.userActivity = userActivity
    }

    /*!
     @abstract Initializes and returns the response object with the success code.
     */
    @objc(successIntentResponseWithSoup:minutes:)
    public static func success(soup: Soup, minutes: NSNumber) -> OrderSoupIntentResponse {
        let intentResponse = OrderSoupIntentResponse(code: .success, userActivity: nil)
        intentResponse.soup = soup
        intentResponse.minutes = minutes
        return intentResponse
    }

    /*!
     @abstract Initializes and returns the response object with the soldOut code.
     */
    @objc(soldOutIntentResponseWithSoup:)
    public static func soldOut(soup: Soup) -> OrderSoupIntentResponse {
        let intentResponse = OrderSoupIntentResponse(code: .soldOut, userActivity: nil)
        intentResponse.soup = soup
        return intentResponse
    }

}

@available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
@objc public enum OrderSoupQuantityUnsupportedReason: Int {
    case negativeNumbersNotSupported = 1
    case greaterThanMaximumValue
    case lessThanMinimumValue
}

@available(iOS 13.0, macOS 11.0, watchOS 6.0, *)
@objc(OrderSoupQuantityResolutionResult)
public class OrderSoupQuantityResolutionResult: INIntegerResolutionResult {
    @objc(unsupportedForReason:)
    public class func unsupported(forReason reason: OrderSoupQuantityUnsupportedReason) -> Self {
        return __unsupported(withReason: reason.rawValue)
    }
}

#endif
