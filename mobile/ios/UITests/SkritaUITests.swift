import XCTest

final class SkritaUITests: XCTestCase {
    @MainActor
    func testDemoNavigation() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Fictional demo"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["3 activities"].exists)
        // The filter rows push the first card's map toward the tab bar; reveal it.
        let cardMap = app.descendants(matching: .any)["activityCardMap"].firstMatch
        for _ in 0..<3 where !cardMap.waitForExistence(timeout: 5) { app.swipeUp() }
        XCTAssertTrue(cardMap.exists)
        for _ in 0..<4 where !app.staticTexts["3 activities"].isHittable { app.swipeDown() }
        // Current-library record counts from the synthetic fixture (4 on ride 5).
        XCTAssertTrue(app.descendants(matching: .any)["activityCardPRs"].firstMatch.exists)
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "4 current library records")).firstMatch.exists)
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 10))
        let fullMap = app.buttons["Open full-screen map"]
        XCTAssertTrue(fullMap.waitForExistence(timeout: 10))
        fullMap.tap()
        XCTAssertTrue(app.navigationBars["Activity map"].waitForExistence(timeout: 10))
        app.buttons["Done"].tap()
        for _ in 0..<8 {
            if app.segmentedControls["splitUnits"].waitForExistence(timeout: 3) { break }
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
        app.tabBars.buttons["Records"].tap()
        XCTAssertTrue(app.navigationBars["Records"].exists)
        app.tabBars.buttons["Training"].tap()
        XCTAssertTrue(app.navigationBars["Training"].exists)
        XCTAssertTrue(app.descendants(matching: .any)["trainingChart"].exists)
        app.tabBars.buttons["Segments"].tap()
        XCTAssertTrue(app.navigationBars["Segments"].exists)
        app.tabBars.buttons["Settings"].tap()
        XCTAssertTrue(app.textFields["serverURL"].exists)
        XCTAssertTrue(app.secureTextFields["serverToken"].exists)
    }

    /// Type into the list's search field (iOS may place it in the navigation bar or tab bar).
    @MainActor
    private func search(_ app: XCUIApplication, _ text: String) {
        let field = app.searchFields.firstMatch
        for _ in 0..<3 where !field.waitForExistence(timeout: 5) { app.swipeDown() }
        XCTAssertTrue(field.exists)
        field.tap()
        dismissSystemPrompts()
        field.typeText(text)
        dismissSystemPrompts()
    }

    /// A fresh simulator can show an "Enable Dictation?" alert on first keyboard use.
    @MainActor
    private func dismissSystemPrompts() {
        let notNow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Not Now"]
        if notNow.waitForExistence(timeout: 3) { notNow.tap() }
    }

    /// Clear and close the search so the keyboard no longer covers the tab bar or filters.
    @MainActor
    private func endSearch(_ app: XCUIApplication) {
        app.searchFields.firstMatch.buttons.firstMatch.tap()
        dismissSystemPrompts()
        for label in ["Close", "Cancel"] where app.keyboards.firstMatch.exists {
            let button = app.buttons[label].firstMatch
            if button.exists { button.tap() }
        }
        if app.keyboards.firstMatch.exists { app.swipeDown() }
        XCTAssertFalse(app.keyboards.firstMatch.waitForExistence(timeout: 2))
    }

    override func setUp() {
        continueAfterFailure = false
        addUIInterruptionMonitor(withDescription: "Dictation prompt") { alert in
            guard alert.buttons["Not Now"].exists else { return false }
            alert.buttons["Not Now"].tap()
            return true
        }
    }

    @MainActor
    func testDemoSearchFiltersAndProgressivePages() throws {
        let app = XCUIApplication()
        // One summary per page exercises infinite scroll over the three fictional rides.
        app.launchArguments = ["--uitest-demo", "--uitest-page-size", "1"]
        app.launch()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        let oldest = app.staticTexts["Demo ride 1 — synthetic"]
        for _ in 0..<6 where !oldest.exists { app.swipeUp() }
        XCTAssertTrue(oldest.waitForExistence(timeout: 10))
        for _ in 0..<6 where !app.staticTexts["3 activities"].isHittable { app.swipeDown() }
        search(app, "ride 3")
        XCTAssertTrue(app.staticTexts["1 activity"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["Demo ride 3 — synthetic"].exists)
        XCTAssertFalse(app.staticTexts["Demo ride 5 — synthetic"].exists)
        endSearch(app)
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        // A date range before the fictional rides matches nothing.
        let dates = app.switches["dateFilter"]
        for _ in 0..<4 where !dates.exists { app.swipeDown() }
        XCTAssertTrue(dates.waitForExistence(timeout: 5))
        dates.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)).tap()
        XCTAssertTrue(app.staticTexts["0 activities"].waitForExistence(timeout: 10))
    }

    @MainActor
    func testSimulatorConnectsToRunningDemoServer() throws {
        // Run with an isolated synthetic backend (default port 8765; override with
        // TEST_RUNNER_SKRITA_UITEST_URL). No user account.
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server, "--uitest-page-size", "2"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.staticTexts["3 activities"].exists)
        let oldest = app.staticTexts["Demo ride 1 — synthetic"]
        for _ in 0..<6 where !oldest.exists { app.swipeUp() }
        XCTAssertTrue(oldest.waitForExistence(timeout: 10))
        for _ in 0..<6 where !app.staticTexts["3 activities"].isHittable { app.swipeDown() }
        search(app, "RIDE 5")
        XCTAssertTrue(app.staticTexts["1 activity"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["Demo ride 5 — synthetic"].exists)
        endSearch(app)
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        dismissSystemPrompts()
        app.tabBars.buttons["Settings"].tap()
        XCTAssertTrue(app.staticTexts["Garmin sync: not connected"].waitForExistence(timeout: 10))
        app.terminate()
        // A new process restores connection credentials/configuration and cached data.
        app.launchArguments = []
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.staticTexts["3 activities"].exists)
    }
}
