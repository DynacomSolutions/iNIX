import StoreKit

// 7.INIX-290: StoreKit 2 products and current entitlements, from the 5.INIX-027 Store.swift shape (purchase omitted: its signature differs on visionOS). Compile and link only: nothing here has run.
// probe: storekit
func runProbe() async {
    let products = (try? await Product.products(for: ["uk.co.dynacom.inix.syscaps.pro"])) ?? []
    var owned: [String] = []
    for await result in Transaction.currentEntitlements { if case .verified(let t) = result { owned.append(t.productID) } }
    print(products.count, owned)
}
