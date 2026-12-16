import Foundation

/// The outbox's words sent again (spec d3626933 §2.4): when the hub answers anything (the window's first request, any
/// later one) and something may wait, what waits goes now — the same bytes, the same client_id, one at a time in the
/// order written; a try the hub does not take (no answer, 5xx, 408, 429) ends the pass, the next answer of the hub starts
/// another. Nothing here reads a body: the status decides (Outbox.settle). The same as Android's OutboxSend.
public final class OutboxSend {
    /// A request to the hub over the window's channel: (target, headers, body) -> (status, answer); throws — no answer.
    public typealias Execute = (_ target: String, _ headers: [(String, String)], _ body: Data) throws -> (Int, Data)

    private let outbox: Outbox
    private let execute: Execute
    private let run: (@escaping () -> Void) -> Void
    private let clock: () -> Int64
    private let lock = NSLock()
    private var busy = false
    private var maybe = true   // something may wait (unknown at the start: the entries of an earlier run)
    // after a pass the hub did not take: the next one waits pauseMs (it answers every request of the page meanwhile,
    // each would start one)
    private var notBefore: Int64 = 0

    /// The pause after a pass the hub did not take.
    public static let pauseMs: Int64 = 3000

    public init(outbox: Outbox, execute: @escaping Execute, run: @escaping (@escaping () -> Void) -> Void,
                clock: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970 * 1000) }) {
        self.outbox = outbox
        self.execute = execute
        self.run = run
        self.clock = clock
    }

    /// An entry stays waiting: the next kick() sends it.
    public func waiting() {
        lock.lock()
        maybe = true
        lock.unlock()
    }

    /// The hub answered: what waits goes, unless nothing may wait or a pass is on its way. `done` — the pass ended (or
    /// none was needed): iOS ends its background time with it.
    public func kick(done: @escaping () -> Void = {}) {
        lock.lock()
        let go = maybe && !busy && clock() >= notBefore
        if go { busy = true }
        lock.unlock()
        guard go else { return done() }
        run { [self] in
            _ = pass()
            lock.lock()
            busy = false
            lock.unlock()
            done()
        }
    }

    /// One pass: -> true when everything due went and the hub took it (tests).
    @discardableResult
    public func pass() -> Bool {
        lock.lock()
        maybe = false
        lock.unlock()
        for e in outbox.due() {
            let cid = String(e.id.dropFirst(Outbox.prefix.count + 1))
            let got: (Int, Data)
            do {
                got = try execute(e.target, [("Content-Type", e.type), ("X-Hub", "1"), (Outbox.header, cid)], e.body)
            } catch {
                return later()
            }
            _ = outbox.settle(e.id, status: got.0, answer: got.1)
            if got.0 >= 500 || got.0 == 408 || got.0 == 429 { return later() }   // the hub does not take it now: later, in order
        }
        return true
    }

    private func later() -> Bool {
        lock.lock()
        maybe = true
        notBefore = clock() + Self.pauseMs
        lock.unlock()
        return false
    }

    /// What of an answer is kept for the page (a send's answer is a few hundred bytes).
    public static let answerMax = 1 << 20
}
