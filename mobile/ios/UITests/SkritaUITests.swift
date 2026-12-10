import XCTest

final class SkritaUITests: XCTestCase {
    @MainActor
    func testDemoNavigation() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Fictional demo"].waitForExistence(timeout: 10))
        // Home is the first tab; its cards come from the bundled fictional multi-sport sample.
        XCTAssertTrue(app.navigationBars["Home"].exists)
        let thisWeek = app.descendants(matching: .any)["homeThisWeekCard"].firstMatch
        XCTAssertTrue(thisWeek.waitForExistence(timeout: 10))
        thisWeek.tap()
        XCTAssertTrue(app.navigationBars["Progress"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["progressTotal"].waitForExistence(timeout: 10))
        app.segmentedControls["progressRange"].buttons["1Y"].tap()
        XCTAssertTrue(app.staticTexts["progressTotal"].waitForExistence(timeout: 10))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        for _ in 0..<8 {
            if app.staticTexts["Recent best efforts"].exists || app.staticTexts["RECENT BEST EFFORTS"].exists { break }
            app.swipeUp()
        }
        XCTAssertTrue(app.staticTexts["Recent best efforts"].exists || app.staticTexts["RECENT BEST EFFORTS"].exists)
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.descendants(matching: .any)["activityCardMap"].firstMatch.waitForExistence(timeout: 10))
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 10))
        let fullMap = app.buttons["Open full-screen map"]
        XCTAssertTrue(fullMap.waitForExistence(timeout: 10))
        fullMap.tap()
        XCTAssertTrue(app.navigationBars["Activity map"].waitForExistence(timeout: 10))
        app.buttons["Done"].tap()
        for _ in 0..<6 {
            if app.segmentedControls["splitUnits"].exists { break }
            app.swipeUp()
        }
        XCTAssertTrue(app.segmentedControls["splitUnits"].exists)
        app.segmentedControls["splitUnits"].buttons["Miles"].tap()
        for _ in 0..<6 {
            if app.descendants(matching: .any)["activityChart_altitude"].exists { break }
            app.swipeUp()
        }
        XCTAssertTrue(app.descendants(matching: .any)["activityChart_altitude"].exists)
        app.navigationBars.buttons.element(boundBy: 0).tap()
        app.tabBars.buttons["Training"].tap()
        XCTAssertTrue(app.navigationBars["Training"].exists)
        XCTAssertTrue(app.descendants(matching: .any)["trainingChart"].exists)
        // Records and Segments moved inside Home (UI_SPEC navigation).
        app.tabBars.buttons["Home"].tap()
        for _ in 0..<10 {
            if app.buttons["homeRecordsLink"].isHittable { break }
            app.swipeUp()
        }
        app.buttons["homeRecordsLink"].tap()
        XCTAssertTrue(app.navigationBars["Records"].waitForExistence(timeout: 10))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        app.buttons["homeSegmentsLink"].tap()
        XCTAssertTrue(app.navigationBars["Segments"].waitForExistence(timeout: 10))
        app.tabBars.buttons["Settings"].tap()
        XCTAssertTrue(app.textFields["serverURL"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.secureTextFields["serverToken"].waitForExistence(timeout: 10))
    }

    @MainActor
    func testSimulatorConnectsToRunningDemoServer() throws {
        // Run with an isolated synthetic backend (default port 8765; override with
        // TEST_RUNNER_SKRITA_UITEST_URL); no user account.
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        // Home loads from the server when it advertises home_cards, otherwise explains the fallback.
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 30)
            || app.staticTexts["Home needs a newer server"].exists)
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        app.tabBars.buttons["Settings"].tap()
        let garmin = app.staticTexts["Garmin sync: not connected"]
        for _ in 0..<3 where !garmin.waitForExistence(timeout: 5) { app.swipeUp() }
        XCTAssertTrue(garmin.exists)
        app.terminate()
        // A new process restores connection credentials/configuration and cached data.
        app.launchArguments = []
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
    }
}
