import CryptoKit
import Foundation
import XCTest
@testable import HubKit

/// The keeper of the hub's stream (spec d3626933 §2.2): what a page following it gets — the kept generation, then the
/// live frames — and when it wants a connection; by the cases Android checks too (mobile/test/kept-stream.json), and the
/// disk's failures: a frame read back broken, a disk that refuses, a write after the keeper stopped.
final class KeptStreamTests: XCTestCase {
    var dir: URL!
    let key = SymmetricKey(size: .bits256)
    var clock: Int64 = 0

    override func setUp() {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent("hub-kept-\(UUID().uuidString)")
        clock = 0
    }

    override func tearDown() { try? FileManager.default.removeItem(at: dir) }

    private func f(_ event: String, _ data: String) -> FrameStore.Frame { FrameStore.Frame(event: event, data: Data(data.utf8)) }

    /// What the page got so far, each [event, data], ["end"] for its end.
    private func drain(_ p: KeptStream.Follower) -> [[String]] {
        var out: [[String]] = []
        let sse = SseFrames()
        loop: while true {
            switch p.next(wait: 0) {
            case .quiet: break loop
            case .end: out.append(["end"]); break loop
            case .bytes(let b): for x in try! sse.feed(b) { out.append([x.event, String(decoding: x.data, as: UTF8.self)]) }
            }
        }
        return out
    }

    func testTheSharedCases() throws {
        let steps = try json("kept-stream.json")["steps"] as! [[String: Any]]
        let k = KeptStream(store: FrameStore(dir: dir, key: key)) { [unowned self] in self.clock }
        var pages: [String: KeptStream.Follower] = [:]
        for (i, st) in steps.enumerated() {
            let what = "step \(i + 1): \(st)"
            switch st["do"] as! String {
            case "up": k.up(f(st["event"] as! String, st["data"] as! String))
            case "down": k.down()
            case "follow":
                let p = k.follow(fresh: st["fresh"] as! Bool)
                if st.keys.contains("want"), st["want"] is NSNull { XCTAssertNil(p, what) } else { pages[st["who"] as! String] = p! }
            case "drain": XCTAssertEqual(drain(pages[st["who"] as! String]!), st["want"] as! [[String]], what)
            case "leave": k.leave(pages[st["who"] as! String]!)
            case "wanted": XCTAssertEqual(k.wanted, st["want"] as! Bool, what)
            case "new": XCTAssertEqual(k.takeNew(), st["want"] as! Bool, what)
            case "clock": clock += (st["ms"] as! NSNumber).int64Value
            case "disable": k.disable()
            default: XCTFail("unknown step \(what)")
            }
        }
    }

    func testAFrameReadBackBrokenIsNotLiveAndANewConnectionIsAskedFor() throws {
        let k = KeptStream(store: FrameStore(dir: dir, key: key)) { [unowned self] in self.clock }
        k.up(f("snapshot", "S"))
        k.up(f("patch", "p1"))
        k.up(f("patch", "p2"))
        let g = try FileManager.default.contentsOfDirectory(atPath: dir.path).first { $0.hasPrefix("gen-") }!
        let patches = dir.appendingPathComponent(g).appendingPathComponent("patches")
        var b = try Data(contentsOf: patches)
        b[b.count - 1] ^= 0xff   // the last patch's last byte
        try b.write(to: patches)
        let p = k.follow(fresh: false)!
        XCTAssertEqual(drain(p), [["kept", "{\"gen\":1}"], ["kept-snapshot", "S"], ["kept-patch", "p1"], ["kept-end", "{\"live\":false}"]])
        XCTAssertTrue(k.takeNew(), "a new connection heals it")
        k.up(f("patch", "p3"))
        XCTAssertEqual(drain(p), [], "no patch on top of a state it does not have")
        k.up(f("snapshot", "S2"))
        XCTAssertEqual(drain(p), [["snapshot", "S2"]])
    }

    func testADiskThatRefusesKeepsTheLiveStreamAndAsksANewConnectionAtMostOnceAMinute() throws {
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let blocked = dir.appendingPathComponent("blocked")
        try Data("a file where the folder would be".utf8).write(to: blocked)
        let k = KeptStream(store: FrameStore(dir: blocked.appendingPathComponent("stream"), key: key)) { [unowned self] in self.clock }
        let a = k.follow(fresh: false)!
        _ = drain(a)
        k.up(f("snapshot", "S"))
        k.up(f("patch", "p1"))
        XCTAssertEqual(drain(a), [["snapshot", "S"], ["patch", "p1"]])   // the page lives on
        XCTAssertFalse(k.takeNew(), "a new connection would be refused too")
        let b = k.follow(fresh: false)!
        XCTAssertEqual(drain(b), [["kept", "{\"gen\":0}"], ["kept-end", "{\"live\":false}"]])
        XCTAssertTrue(k.takeNew(), "a page that came gets a snapshot")
        _ = k.follow(fresh: false)
        XCTAssertFalse(k.takeNew(), "not again within a minute")
        clock += KeptStream.brokenAgainMs
        XCTAssertTrue(k.takeNew(), "a page still waiting for a snapshot gets one when the minute is up")
        XCTAssertFalse(k.takeNew())
    }

    func testNothingIsWrittenOnceStopped() {
        let k = KeptStream(store: FrameStore(dir: dir, key: key)) { [unowned self] in self.clock }
        let p = k.follow(fresh: false)!
        k.stop()
        try? FileManager.default.removeItem(at: dir)   // the sign-out's wipe
        k.up(f("snapshot", "late"))
        k.up(f("patch", "late"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: dir.path), "a late frame makes no folder again")
        XCTAssertEqual(drain(p), [["kept", "{\"gen\":0}"], ["kept-end", "{\"live\":false}"], ["end"]])
        XCTAssertNil(k.follow(fresh: false))
        XCTAssertFalse(k.wanted)
    }
}
