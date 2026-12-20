import XCTest
@testable import SkritaCore

final class OnThisDayTests: XCTestCase {
    private let zone = TimeZone(identifier: "America/Denver")!
    private func item(_ id: String, _ start: String?, photo: Bool = false) -> ActivitySummary {
        ActivitySummary(id: id, name: id, sport: "running", start: start, end: nil, analysis: nil,
                        prCount: nil, photoCount: photo ? 1 : 0, coverPhotoId: nil)
    }
    private func pick(_ activities: [ActivitySummary], on date: String, last: String? = nil, dismissed: String? = nil) -> OnThisDay? {
        OnThisDay.pick(from: activities, now: APIJSON.date(date)!, zone: zone,
                       lastShown: last.flatMap(APIJSON.date), dismissed: dismissed.flatMap(APIJSON.date))
    }
    func testLocalDayRatherThanUTCAndStableChoice() {
        let rides = [item("today", "2026-12-19T16:00:00Z"), item("unknown", nil), item("future", "2027-12-19T17:00:00Z"),
                     item("wrong day", "2025-12-19T03:00:00Z"), item("last", "2025-12-19T12:00:00Z"),
                     item("photo", "2022-12-20T04:00:00.123Z", photo: true)]
        let now = "2026-12-19T17:00:00Z"
        XCTAssertEqual(pick(rides, on: now)?.years, 4)
        XCTAssertEqual(pick(rides.reversed(), on: now)?.activity.id, "photo")
        XCTAssertEqual(pick(Array(rides.dropLast()), on: now)?.years, 1)
        XCTAssertNil(pick(Array(rides.prefix(4)), on: now))
    }
    func testCadenceAcrossDaylightSavingAndDismissal() {
        let rides = [item("one", "2025-03-10T17:00:00Z")]
        let now = "2026-03-10T17:00:00Z"
        XCTAssertNil(pick(rides, on: now, last: "2026-03-04T20:00:00Z"))
        XCTAssertNotNil(pick(rides, on: now, last: "2026-03-03T20:00:00Z"))
        XCTAssertNotNil(pick(rides, on: now, last: now))
        XCTAssertNil(pick(rides, on: now, last: now, dismissed: now))
    }
    func testLeapDayOnlyMatchesLeapDay() {
        let rides = [item("leap", "2024-02-29T15:00:00Z")]
        XCTAssertNil(pick(rides, on: "2026-02-28T20:00:00Z"))
        XCTAssertNil(pick(rides, on: "2026-03-01T20:00:00Z"))
        XCTAssertEqual(pick(rides, on: "2028-02-29T20:00:00Z")?.years, 4)
    }
}
