import XCTest
@testable import SkritaCore

final class InsightsTests: XCTestCase {
    private let sparse = #"""
    {"as_of":"2026-12-19","timezone":"UTC","version":"1.0.0",
     "today":{"state":"unknown","title":"No recovery reading","reasons":[],
       "hrv":{"last":null,"average":null,"average_nights":0,"normal_low":null,"normal_high":null,"position":null,"expected":null,"typical":null,"unexpected_sd":null},
       "resting_hr":{"last":52,"average":50.5,"average_nights":3,"normal_low":null,"normal_high":null,"position":null,"expected":null,"typical":null,"unexpected_sd":null},
       "sleep_s":null,"yesterday_load":0,"yesterday_percentile":null},
     "focus":[{"id":"a","title":"A","detail":"B","source":null,"source_url":null}],
     "week":{"start":"2026-12-14","so_far":0,"text":"Not enough history."},
     "block":{"start":"2026-11-22","end":"2026-12-19","usual_weeks":12,"nights":0,
       "measures":[{"id":"hrv","title":"Overnight HRV","unit":"ms","current":null,"usual":null,"last_year":null,"trend":null},{"id":"load","title":"Load","unit":""}]},
     "intensity":{"days":28,"seconds":0},
     "patterns":{"days":1095,"big_day_load":null,"items":[],"rebound":[{"days_after":1,"nights":2,"change_pct":null}]},
     "unscored_activities":2,"sources":[]}
    """#

    func testNullsAndAbsentValuesDecode() throws {
        let result = try APIJSON.decoder().decode(Insights.self, from: Data(sparse.utf8))
        XCTAssertNil(result.today.hrv.average)
        XCTAssertNil(result.today.sleepS)
        XCTAssertEqual(result.today.restingHr.average, 50.5)
        XCTAssertNil(result.focus[0].sourceUrl)
        XCTAssertNil(result.week.low)
        XCTAssertNil(result.week.mode)
        XCTAssertNil(result.week.runCapM)
        XCTAssertNil(result.block.measures[0].lastYear)
        XCTAssertNil(result.block.measures[1].current)
        XCTAssertNil(result.intensity.easy)
        XCTAssertNil(result.patterns.rebound[0].changePct)
        XCTAssertEqual(result.unscoredActivities, 2)
    }

    func testDemoAnswersInsightsForItsOwnDayOnly() async throws {
        let client = try APIClient.demo()
        XCTAssertTrue(try APIJSON.demo().library.capabilities.features.contains("insights"))
        let result = try await client.insights(asOf: APIJSON.demoToday, timezone: "America/Denver")
        XCTAssertFalse(result.today.title.isEmpty)
        XCTAssertFalse(result.focus.isEmpty)
        XCTAssertFalse(result.block.measures.isEmpty)
        XCTAssertFalse(result.patterns.items.isEmpty)
        XCTAssertFalse(result.sources.isEmpty)
        XCTAssertNotNil(result.week.runCapM)
        do { _ = try await client.insights(asOf: "2026-04-14", timezone: "America/Denver"); XCTFail("Expected a mismatch") }
        catch let error as APIError { XCTAssertEqual(error, .invalidResponse) }
    }
}
