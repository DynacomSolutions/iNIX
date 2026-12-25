import Foundation

/// Actor with isolated mutable state (capability: swift-actor).
public actor Ledger {
    private var balances: [String: Int] = [:]
    public init() {}

    public func deposit(_ amount: Int, to account: String) {
        balances[account, default: 0] += amount
    }

    /// Throws a typed error when funds are short; state is unchanged on failure.
    public func withdraw(_ amount: Int, from account: String) throws(ShareError) {
        let have = balances[account, default: 0]
        guard have >= amount else { throw .invalidInput("insufficient funds: \(have) < \(amount)") }
        balances[account] = have - amount
    }

    public func balance(of account: String) -> Int { balances[account, default: 0] }
}

/// async/await, structured concurrency and cancellation (capability: swift-concurrency).
public enum Work {
    /// Squares inputs in a task group; results keep input order.
    public static func squares(_ inputs: [Int]) async -> [Int] {
        await withTaskGroup(of: (Int, Int).self) { group in
            for (i, n) in inputs.enumerated() { group.addTask { (i, n * n) } }
            var out = [Int](repeating: 0, count: inputs.count)
            for await (i, v) in group { out[i] = v }
            return out
        }
    }

    /// Sleeps in small steps and checks cancellation; returns the number of completed steps.
    public static func steps(_ count: Int, stepNanoseconds: UInt64 = 5_000_000) async throws -> Int {
        var done = 0
        for _ in 0..<count {
            try Task.checkCancellation()
            try await Task.sleep(nanoseconds: stepNanoseconds)
            done += 1
        }
        return done
    }

    /// Races `body` against a deadline; the loser is cancelled and the deadline throws `.timedOut`.
    public static func withTimeout<T: Sendable>(
        nanoseconds: UInt64, _ body: @escaping @Sendable () async throws -> T
    ) async throws -> T {
        try await withThrowingTaskGroup(of: T.self) { group in
            group.addTask { try await body() }
            group.addTask {
                try await Task.sleep(nanoseconds: nanoseconds)
                throw ShareError.timedOut
            }
            defer { group.cancelAll() }
            return try await group.next()!
        }
    }

    /// Runs `body`, reporting through `onCancel` when the surrounding task is cancelled.
    public static func observingCancellation(
        _ onCancel: @escaping @Sendable () -> Void, _ body: @Sendable () async throws -> Int
    ) async rethrows -> Int {
        try await withTaskCancellationHandler(operation: body, onCancel: onCancel)
    }
}

/// Reference flag safe to share across tasks.
public final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false
    public init() {}
    public func set() { lock.lock(); value = true; lock.unlock() }
    public var isSet: Bool { lock.lock(); defer { lock.unlock() }; return value }
}
