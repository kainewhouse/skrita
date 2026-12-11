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
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 20))
        app.tabBars.buttons["Activities"].tap()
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

    /// Page the activity header until a photo page is on screen.
    @MainActor
    private func swipeToPhoto(_ app: XCUIApplication) -> XCUIElement {
        let photo = app.descendants(matching: .any)["activityPhoto"].firstMatch
        for _ in 0..<12 {
            if photo.exists && photo.isHittable { break }
            let header = app.maps.firstMatch
            if header.exists { header.swipeLeft() } else { app.swipeLeft() }
            _ = photo.waitForExistence(timeout: 2)
        }
        return photo
    }

    @MainActor
    func testDemoPhotoCarouselAndViewer() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        // Wait for demo initialization before changing tabs: useDemo clears and reloads
        // the model asynchronously after the root view first appears.
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 20))
        let activitiesTab = app.tabBars.buttons["Activities"]
        XCTAssertTrue(activitiesTab.isHittable)
        activitiesTab.tap()
        XCTAssertTrue(app.navigationBars["Activities"].waitForExistence(timeout: 10))
        XCTAssertTrue(activitiesTab.isSelected)
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        // The card keeps its map and adds a photo count (programmatically drawn demo photos).
        let badge = app.descendants(matching: .any)["activityCardPhotos"].firstMatch
        for _ in 0..<3 where !badge.waitForExistence(timeout: 5) { app.swipeUp() }
        XCTAssertEqual(badge.label, "3 photos")
        XCTAssertTrue(app.descendants(matching: .any)["activityCardMap"].firstMatch.exists)
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 10))
        let photo = swipeToPhoto(app)
        XCTAssertTrue(photo.isHittable)
        photo.tap()
        XCTAssertTrue(app.navigationBars["1 of 3 · Cover"].waitForExistence(timeout: 10))
        app.swipeLeft()
        XCTAssertTrue(app.navigationBars["2 of 3"].waitForExistence(timeout: 10))
        app.buttons["Photo actions"].tap()
        XCTAssertTrue(app.staticTexts["Demo photos cannot be changed"].waitForExistence(timeout: 5)
            || app.buttons["Demo photos cannot be changed"].exists)
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        app.buttons["Done"].firstMatch.tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 10))
    }

    @MainActor
    func testSimulatorAddsViewsAndDeletesPhoto() throws {
        // Synthetic server only (TEST_RUNNER_SKRITA_UITEST_URL). The system photo picker runs
        // out of process, so a debug hook uploads a drawn image through the same pipeline.
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server, "--uitest-synthetic-photo"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        let badge = app.descendants(matching: .any)["activityCardPhotos"].firstMatch
        XCTAssertFalse(badge.exists)
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 15))
        app.buttons["Activity actions"].tap()
        app.buttons["Add synthetic test photo"].tap()
        let photo = swipeToPhoto(app)
        XCTAssertTrue(photo.isHittable)
        // Back on the list, the card shows the new photo without a full refresh.
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(badge.waitForExistence(timeout: 10))
        XCTAssertEqual(badge.label, "1 photo")
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        let again = swipeToPhoto(app)
        XCTAssertTrue(again.isHittable)
        again.tap()
        XCTAssertTrue(app.navigationBars["1 of 1 · Cover"].waitForExistence(timeout: 10))
        app.buttons["Photo actions"].tap()
        app.buttons["Delete photo"].firstMatch.tap()
        let confirm = app.sheets.buttons["Delete photo"].exists ? app.sheets.buttons["Delete photo"] : app.buttons["Delete photo"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.navigationBars["1 of 1 · Cover"].exists)
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        XCTAssertFalse(badge.waitForExistence(timeout: 3))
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
        // Home loads from the server when it advertises home_cards, otherwise explains the fallback.
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 30)
            || app.staticTexts["Home needs a newer server"].exists)
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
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
