@freestanding(expression) public macro dictOrder() -> String = #externalMacro(module: "DictMacros", type: "DictOrder")
public let order: String = #dictOrder()
@freestanding(expression) public macro setOrder() -> String = #externalMacro(module: "DictMacros", type: "SetOrder")
public let setorder: String = #setOrder()
