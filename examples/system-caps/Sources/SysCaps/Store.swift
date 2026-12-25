import StoreKit
#if os(visionOS)
import UIKit
#endif

/// StoreKit 2. The product id lives in fixtures/Products.storekit; a purchase needs the StoreKit test session or a sandbox account (not run).
public enum StoreProbe {
    public static let productID = "uk.co.dynacom.inix.syscaps.pro"

    public static func products() async throws -> [Product] { try await Product.products(for: [productID]) }

    #if os(visionOS)
    // purchase(options:) is unavailable on visionOS in the 27.0 SDK; the sheet needs a scene.
    @MainActor public static func purchase(_ product: Product, in scene: UIScene) async throws -> Bool {
        finish(try await product.purchase(confirmIn: scene))
    }
    #else
    public static func purchase(_ product: Product) async throws -> Bool { finish(try await product.purchase()) }
    #endif

    private static func finish(_ result: Product.PurchaseResult) -> Bool {
        guard case .success(.verified(let transaction)) = result else { return false }
        Task { await transaction.finish() }
        return true
    }

    public static func entitled() async -> [String] {
        var ids: [String] = []
        for await result in Transaction.currentEntitlements { if case .verified(let t) = result { ids.append(t.productID) } }
        return ids
    }
}
