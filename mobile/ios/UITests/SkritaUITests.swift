import XCTest

final class SkritaUITests: XCTestCase {
    @MainActor
    func testSimulatorSegmentResults() throws {
        continueAfterFailure = false
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 12))
        app.tabBars.buttons["Activities"].tap()
        let ride = app.staticTexts["Demo ride 5 — synthetic"]
        XCTAssertTrue(ride.waitForExistence(timeout: 12))
        ride.tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 15))
        let saved = app.buttons["savedSegmentHit"].firstMatch
        for _ in 0..<6 where !saved.isHittable { app.swipeUp() }
        XCTAssertTrue(saved.isHittable)
        saved.tap()
        let mode = app.segmentedControls["segmentMode"]
        XCTAssertTrue(mode.waitForExistence(timeout: 12))
        for _ in 0..<3 where !mode.isHittable { app.swipeUp() }
        let history = app.descendants(matching: .any)["segmentHistoryChart"].firstMatch
        for _ in 0..<3 where !history.exists { app.swipeUp() }
        XCTAssertTrue(history.waitForExistence(timeout: 10))
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = "Personal segment results"
        shot.lifetime = .keepAlways
        add(shot)
        for _ in 0..<3 where !mode.isHittable { app.swipeDown() }
        mode.buttons["Analyze effort"].tap()
        let compare = app.buttons["segmentCompare"]
        for _ in 0..<4 where !compare.isHittable { app.swipeUp() }
        XCTAssertTrue(compare.waitForExistence(timeout: 10))
        compare.tap()
        let other = app.buttons.matching(NSPredicate(format: "label BEGINSWITH '#'" )).firstMatch
        XCTAssertTrue(other.waitForExistence(timeout: 5))
        other.tap()
        let caption = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Dashed lines'" )).firstMatch
        XCTAssertTrue(caption.waitForExistence(timeout: 10))
        let plots = XCTAttachment(screenshot: app.screenshot())
        plots.name = "Segment analysis"
        plots.lifetime = .keepAlways
        add(plots)
        app.navigationBars.buttons.element(boundBy: 0).tap()
        let suggestion = app.buttons["suggestedSegmentHit"].firstMatch
        for _ in 0..<4 where !suggestion.isHittable { app.swipeUp() }
        XCTAssertTrue(suggestion.isHittable)
        suggestion.tap()
        XCTAssertTrue(mode.waitForExistence(timeout: 12))
    }

    @MainActor
    func testDemoNavigation() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Fictional demo"].waitForExistence(timeout: 10))
        // Home is the first tab; its cards come from the bundled fictional library.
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
        XCTAssertTrue(app.staticTexts["49 activities"].waitForExistence(timeout: 10))
        // The filter rows push the first card's map toward the tab bar; reveal it.
        let cardMap = app.descendants(matching: .any)["activityCardMap"].firstMatch
        for _ in 0..<3 where !cardMap.waitForExistence(timeout: 5) { app.swipeUp() }
        XCTAssertTrue(cardMap.exists)
        for _ in 0..<4 where !app.staticTexts["49 activities"].isHittable { app.swipeDown() }
        XCTAssertTrue(app.descendants(matching: .any)["activityCardPRs"].firstMatch.exists)
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label ENDSWITH %@", "current library records")).firstMatch.exists)
        app.staticTexts["Paper Moon ridge ride"].firstMatch.tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 10))
        let fullMap = app.buttons["Open full-screen map"]
        XCTAssertTrue(fullMap.waitForExistence(timeout: 10))
        fullMap.tap()
        XCTAssertTrue(app.navigationBars["Activity map"].waitForExistence(timeout: 10))
        app.buttons["Done"].tap()
        for id in ["activityChart_altitude", "activityChart_speed"] {
            let chart = app.descendants(matching: .any)[id]
            for _ in 0..<7 where !chart.exists { app.swipeUp() }
            XCTAssertTrue(chart.exists)
        }
        let chartShot = XCTAttachment(screenshot: app.screenshot())
        chartShot.name = "Elevation and speed"
        chartShot.lifetime = .keepAlways
        add(chartShot)
        for _ in 0..<10 where !app.segmentedControls["splitUnits"].isHittable { app.swipeUp() }
        XCTAssertTrue(app.segmentedControls["splitUnits"].exists)
        app.segmentedControls["splitUnits"].buttons["Miles"].tap()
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
    func testSimulatorDisplayNameAndMap() throws {
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        let original = "Demo ride 5 — synthetic"
        let edited = original + " loop"
        func shot(_ name: String) {
            let attachment = XCTAttachment(screenshot: app.screenshot())
            attachment.name = name
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 15))
        shot("Home")
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts[original].waitForExistence(timeout: 15))
        XCTAssertTrue(app.descendants(matching: .any)["activityCardMap"].firstMatch.waitForExistence(timeout: 10))
        shot("Feed")
        app.staticTexts[original].tap()
        XCTAssertTrue(app.buttons["Show satellite map"].waitForExistence(timeout: 10))
        shot("Detail")
        app.buttons["Show satellite map"].tap()
        XCTAssertTrue(app.buttons["Show standard map"].waitForExistence(timeout: 10))
        app.maps.firstMatch.swipeLeft()
        app.buttons["Fit entire route"].tap()
        app.buttons["Show standard map"].tap()
        app.buttons["Activity actions"].tap()
        app.buttons["Rename activity"].tap()
        let field = app.descendants(matching: .any)["activityNameField"].firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        dismissSystemPrompts()
        field.typeText(" loop")
        shot("Rename")
        app.buttons["Save"].tap()
        XCTAssertTrue(app.staticTexts[edited].waitForExistence(timeout: 15))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.staticTexts[edited].waitForExistence(timeout: 10))
        app.staticTexts[edited].tap()
        app.buttons["Activity actions"].tap()
        app.buttons["Rename activity"].tap()
        let restore = app.buttons["Restore original name"]
        XCTAssertTrue(restore.waitForExistence(timeout: 10))
        restore.tap()
        XCTAssertTrue(app.navigationBars["Activity"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.staticTexts[original].waitForExistence(timeout: 10))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.staticTexts[original].waitForExistence(timeout: 10))
    }

    @MainActor
    func testSimulatorOnThisDay() throws {
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server, "--uitest-anniversary"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        app.tabBars.buttons["Activities"].tap()
        let memory = app.buttons["anniversaryActivity"]
        for _ in 0..<3 where !memory.isHittable { app.swipeUp() }
        XCTAssertTrue(memory.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["1 year ago · Cycling"].exists)
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = "On this day"
        shot.lifetime = .keepAlways
        add(shot)
        memory.tap()
        XCTAssertTrue(app.staticTexts["Demo ride 3 — synthetic"].waitForExistence(timeout: 10))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        let dismiss = app.buttons["Dismiss memory"]
        for _ in 0..<3 where !dismiss.isHittable { app.swipeDown() }
        dismiss.tap()
        XCTAssertTrue(memory.waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["3 activities"].exists)
    }

    @MainActor
    func testSimulatorDiscoveryAndManualSegment() throws {
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        let explore = app.buttons["exploreRoutes"]
        XCTAssertTrue(explore.waitForExistence(timeout: 15))
        for _ in 0..<4 where !explore.isHittable { app.swipeUp() }
        explore.tap()
        let suggestion = app.buttons["segmentSuggestion"].firstMatch
        let scan = app.buttons["Scan activity history"]
        if scan.waitForExistence(timeout: 3) { scan.tap() }
        XCTAssertTrue(suggestion.waitForExistence(timeout: 30))
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = "Explore routes"
        shot.lifetime = .keepAlways
        add(shot)
        suggestion.tap()
        app.buttons["reviewSegment"].tap()
        let editor = app.navigationBars["Create segment"]
        XCTAssertTrue(editor.waitForExistence(timeout: 12))
        XCTAssertTrue(app.buttons["Save"].isEnabled)
        let selected = XCTAttachment(screenshot: app.screenshot())
        selected.name = "Suggested segment"
        selected.lifetime = .keepAlways
        add(selected)
        app.buttons["Cancel"].tap()
        app.tabBars.buttons["Activities"].tap()
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        app.buttons["Activity actions"].tap()
        app.buttons["Create segment"].tap()
        XCTAssertTrue(editor.waitForExistence(timeout: 12))
        app.buttons["Move start forward"].tap()
        app.buttons["Move finish backward"].tap()
        let name = app.textFields["segmentName"]
        for _ in 0..<3 where !name.isHittable { app.swipeUp() }
        name.tap()
        dismissSystemPrompts()
        name.typeText("Test segment")
        app.buttons["Save"].tap()
        XCTAssertTrue(app.alerts["Segment created"].waitForExistence(timeout: 15))
        app.alerts.buttons["Done"].tap()
        XCTAssertTrue(editor.waitForNonExistence(timeout: 10))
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
        // Five summaries per page exercise infinite scroll over the fictional outings.
        app.launchArguments = ["--uitest-demo", "--uitest-page-size", "5"]
        app.launch()
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 20))
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["49 activities"].waitForExistence(timeout: 10))
        // The ninth activity is on the second page.
        let later = app.staticTexts["Blue Teapot tempo"].firstMatch
        for _ in 0..<14 where !later.exists { app.swipeUp() }
        XCTAssertTrue(later.waitForExistence(timeout: 10))
        for _ in 0..<14 where !(app.staticTexts["49 activities"].exists && app.staticTexts["49 activities"].isHittable) { app.swipeDown() }
        search(app, "kettle")
        XCTAssertTrue(app.staticTexts["4 activities"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["Copper Kettle climb"].firstMatch.exists)
        XCTAssertFalse(app.staticTexts["Paper Moon ridge ride"].exists)
        endSearch(app)
        XCTAssertTrue(app.staticTexts["49 activities"].waitForExistence(timeout: 10))
        // The demo's default range is the month before its last day.
        let dates = app.switches["dateFilter"]
        for _ in 0..<4 where !dates.exists { app.swipeDown() }
        XCTAssertTrue(dates.waitForExistence(timeout: 5))
        dates.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)).tap()
        XCTAssertTrue(app.staticTexts["16 activities"].waitForExistence(timeout: 10))
    }

    /// The demo answers the screens that otherwise need a server.
    @MainActor
    func testDemoServerScreens() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 20))
        func open(_ id: String, _ screen: String) {
            let link = app.descendants(matching: .any)[id].firstMatch
            for _ in 0..<6 where !(link.exists && link.isHittable) { app.swipeUp() }
            link.tap()
            XCTAssertTrue(app.navigationBars[screen].waitForExistence(timeout: 10), screen)
        }
        func back() { app.navigationBars.buttons.element(boundBy: 0).tap() }
        func shot(_ name: String) {
            let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            attachment.name = name
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        func reveal(_ element: XCUIElement, _ name: String) {
            for _ in 0..<8 where !(element.exists && element.isHittable) { app.swipeUp() }
            XCTAssertTrue(element.exists, name)
            shot(name)
        }
        shot("insights-home")
        open("homeInsights", "Insights")
        XCTAssertTrue(app.descendants(matching: .any)["insightsState"].firstMatch.waitForExistence(timeout: 10))
        shot("insights-top")
        reveal(app.descendants(matching: .any)["coachHeadline"].firstMatch, "insights-coach")
        XCTAssertFalse(app.buttons["askCoach"].exists)  // the demo never contacts a model
        reveal(app.descendants(matching: .any)["coachWatch"].firstMatch, "insights-coach-end")
        reveal(app.descendants(matching: .any)["logEntry"].firstMatch, "insights-log")
        XCTAssertFalse(app.buttons["logSession"].exists)  // the demo cannot be edited
        reveal(app.staticTexts.matching(NSPredicate(format: "label ==[c] 'Focus on'")).firstMatch, "insights-focus")
        reveal(app.descendants(matching: .any)["insightsRunCap"].firstMatch, "insights-week")
        reveal(app.descendants(matching: .any)["insightsMeasure_hrv"].firstMatch, "insights-block")
        reveal(app.descendants(matching: .any)["insightsPattern_late_night_hrv"].firstMatch, "insights-recovery")
        reveal(app.descendants(matching: .any)["insightsAbout"].firstMatch, "insights-about")
        app.swipeUp()
        shot("insights-bottom")
        back()
        for _ in 0..<3 { app.swipeDown() }
        open("exploreRoutes", "Explore routes")
        XCTAssertTrue(app.buttons["segmentSuggestion"].firstMatch.waitForExistence(timeout: 10))
        back()
        open("homeGarminTrends", "Garmin trends")
        XCTAssertTrue(app.segmentedControls["garminRange"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Previous 28 days"].exists)
        back()
        app.tabBars.buttons["Training"].tap()
        app.segmentedControls["trainingRange"].buttons["1Y"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["trainingChart"].firstMatch.waitForExistence(timeout: 10))
        open("trainingLogLink", "Training log")
        XCTAssertEqual(app.staticTexts["trainingYear"].label, "2026")
        XCTAssertTrue(app.descendants(matching: .any)["trainingTotal_activities"].waitForExistence(timeout: 10))
        back()
        open("powerLink", "Power")
        XCTAssertTrue(app.segmentedControls["powerRange"].waitForExistence(timeout: 10))
        back()
        open("paceLink", "Pace")
        app.tabBars.buttons["Activities"].tap()
        let memory = app.buttons["anniversaryActivity"]
        for _ in 0..<4 where !(memory.exists && memory.isHittable) { app.swipeUp() }
        XCTAssertTrue(memory.waitForExistence(timeout: 10))
    }

    /// Hold and slide reads each day and must not become the system's swipe back.
    @MainActor
    func testDemoGarminTrendsHoldAndSlide() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        let link = app.descendants(matching: .any)["homeGarminTrends"].firstMatch
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 20))
        for _ in 0..<6 where !(link.exists && link.isHittable) { app.swipeUp() }
        link.tap()
        let title = app.navigationBars["Garmin trends"]
        XCTAssertTrue(title.waitForExistence(timeout: 10))
        let chart = app.descendants(matching: .any)["garminTrendsChart"].firstMatch
        XCTAssertTrue(chart.waitForExistence(timeout: 10))
        let reading = app.descendants(matching: .any)["garminTrendsReading_resting_heart_rate"].firstMatch
        // The identifier belongs to groups of bars, so x is a share of the screen width.
        func at(_ x: CGFloat) -> XCUICoordinate {
            app.coordinate(withNormalizedOffset: .zero)
                .withOffset(CGVector(dx: app.frame.width * x, dy: chart.frame.midY))
        }

        at(0.3).tap()
        XCTAssertTrue(reading.waitForExistence(timeout: 5), "tap")
        at(0.3).tap()
        XCTAssertTrue(reading.waitForNonExistence(timeout: 5), "a second tap clears")
        at(0.3).press(forDuration: 0.6)
        XCTAssertTrue(reading.waitForExistence(timeout: 5), "a hold without sliding stays selected")
        at(0.3).tap()
        XCTAssertTrue(reading.waitForNonExistence(timeout: 5), "a tap clears after a hold")
        at(0.3).tap()
        XCTAssertTrue(reading.waitForExistence(timeout: 5), "tap")
        let tapped = reading.label
        at(0.3).press(forDuration: 0.5, thenDragTo: at(0.75), withVelocity: .slow, thenHoldForDuration: 0.2)
        XCTAssertTrue(title.exists, "sliding right must not go back")
        XCTAssertTrue(reading.exists, "the last day stays selected")
        let right = reading.label
        XCTAssertNotEqual(right, tapped)
        at(0.75).press(forDuration: 0.5, thenDragTo: at(0.15), withVelocity: .slow, thenHoldForDuration: 0.2)
        XCTAssertTrue(title.exists)
        XCTAssertNotEqual(reading.label, right)
        let shot = XCTAttachment(screenshot: app.screenshot()); shot.name = "garmin-slide"; shot.lifetime = .keepAlways; add(shot)

        // A plain vertical swipe on a chart still scrolls the page.
        let top = chart.frame.minY
        at(0.5).press(forDuration: 0, thenDragTo: at(0.5).withOffset(CGVector(dx: 0, dy: -250)), withVelocity: .fast, thenHoldForDuration: 0)
        XCTAssertTrue(!chart.exists || chart.frame.minY < top - 60, "the page scrolls")
    }

    /// Photos sit in a strip below the map; the map stays on screen and interactive.
    @MainActor
    private func firstPhoto(_ app: XCUIApplication) -> XCUIElement {
        let photo = app.descendants(matching: .any)["activityPhoto"].firstMatch
        XCTAssertTrue(photo.waitForExistence(timeout: 20))
        let map = app.maps.firstMatch
        XCTAssertTrue(map.exists && map.isHittable)
        map.swipeLeft()
        XCTAssertTrue(map.exists && map.isHittable, "dragging the map must pan it, not page it away")
        XCTAssertLessThanOrEqual(map.frame.maxY, photo.frame.minY + 1)
        return photo
    }

    /// Imperial is the default; Settings switches every screen to metric and back.
    @MainActor
    func testDemoUnitsSetting() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 20))
        func choose(_ name: String) {
            app.tabBars.buttons["Settings"].tap()
            let option = app.segmentedControls["unitsPicker"].buttons[name]
            for _ in 0..<4 where !(option.exists && option.isHittable) { app.swipeUp() }
            option.tap()
            app.tabBars.buttons["Activities"].tap()
        }
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["9.44 mi"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts["15.20 km"].exists)
        choose("Metric")
        XCTAssertTrue(app.staticTexts["15.20 km"].firstMatch.waitForExistence(timeout: 10))
        choose("Imperial")
        XCTAssertTrue(app.staticTexts["9.44 mi"].firstMatch.waitForExistence(timeout: 10))
        app.staticTexts["Paper Moon ridge ride"].firstMatch.tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["1606 ft"].firstMatch.exists)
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
        XCTAssertTrue(app.staticTexts["49 activities"].waitForExistence(timeout: 10))
        // The card keeps its map and adds a photo count (programmatically drawn demo photos).
        let badge = app.descendants(matching: .any)["activityCardPhotos"].firstMatch
        for _ in 0..<3 where !badge.waitForExistence(timeout: 5) { app.swipeUp() }
        XCTAssertEqual(badge.label, "3 photos")
        XCTAssertTrue(app.descendants(matching: .any)["activityCardMap"].firstMatch.exists)
        app.staticTexts["Paper Moon ridge ride"].firstMatch.tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityHeadline"].waitForExistence(timeout: 10))
        let photo = firstPhoto(app)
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
        let photo = firstPhoto(app)
        XCTAssertTrue(photo.isHittable)
        // Back on the list, the card shows the new photo without a full refresh.
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(badge.waitForExistence(timeout: 10))
        XCTAssertEqual(badge.label, "1 photo")
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        let again = firstPhoto(app)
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

    /// Weekly training log and year calendar against the synthetic server. Its three rides are
    /// fixed on 2026-01-01, -03 and -05, so the test jumps to that month instead of using today.
    @MainActor
    func testSimulatorTrainingLogAndCalendar() throws {
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        app.tabBars.buttons["Training"].tap()
        let entry = app.buttons["trainingLogLink"].firstMatch
        XCTAssertTrue(entry.waitForExistence(timeout: 15))
        // Let the tab's first server refresh settle (trend section present) before navigating.
        XCTAssertTrue(app.staticTexts["Training trends"].waitForExistence(timeout: 15))
        XCTAssertTrue(entry.isHittable)
        entry.tap()
        XCTAssertTrue(app.navigationBars["Training log"].waitForExistence(timeout: 10))
        let any = app.descendants(matching: .any)
        let year = any["trainingYear"].firstMatch
        XCTAssertTrue(year.waitForExistence(timeout: 15))
        // Jump to 2026 and January.
        let field = app.textFields["trainingYearField"]
        field.tap()
        dismissSystemPrompts()
        // The first-use dictation alert can steal focus; focus the field again if so.
        if !app.keyboards.firstMatch.waitForExistence(timeout: 5) { field.tap() }
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 10))
        field.typeText("2026")
        app.buttons["trainingYearGo"].tap()
        dismissSystemPrompts()
        XCTAssertTrue(app.staticTexts["trainingYear"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.staticTexts["trainingYear"].label, "2026")
        let monthPicker = app.buttons["trainingMonthPicker"].exists ? app.buttons["trainingMonthPicker"] : any["trainingMonthPicker"].firstMatch
        XCTAssertTrue(monthPicker.waitForExistence(timeout: 5))
        monthPicker.tap()
        let january = app.buttons["January"].firstMatch
        XCTAssertTrue(january.waitForExistence(timeout: 5))
        january.tap()
        // January 2026 totals from the server: 3 rides, 31 minutes, 5.8 mi, 7 current-library PRs.
        func total(_ key: String) -> XCUIElement { any["trainingTotal_\(key)"].firstMatch }
        XCTAssertTrue(total("activities").waitForExistence(timeout: 15))
        XCTAssertEqual(total("activities").label, "Activities, 3")
        XCTAssertEqual(total("time").label, "Time, 0h 31m")
        XCTAssertEqual(total("distance").label, "Distance, 5.8 mi")
        XCTAssertEqual(total("prs").label, "PRs, 7")
        // Tap only the ride 5 bubble; its detail screen opens.
        let bubble = any.matching(NSPredicate(format: "identifier BEGINSWITH 'trainingBubble_' AND label BEGINSWITH 'Demo ride 5'")).firstMatch
        for _ in 0..<8 where !(bubble.exists && bubble.isHittable) { app.swipeUp() }
        XCTAssertTrue(bubble.isHittable)
        bubble.tap()
        XCTAssertTrue(any["activityHeadline"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.staticTexts["Demo ride 5 — synthetic"].exists || any["activityHeadline"].label.contains("ride 5"))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.navigationBars["Training log"].waitForExistence(timeout: 10))
        // Year view: same totals, then a month tile returns to that month's weekly log.
        for _ in 0..<8 where !app.segmentedControls["trainingViewPicker"].isHittable { app.swipeDown() }
        app.segmentedControls["trainingViewPicker"].buttons["Year"].tap()
        XCTAssertTrue(total("activities").waitForExistence(timeout: 15))
        XCTAssertEqual(total("activities").label, "Activities, 3")
        XCTAssertEqual(total("time").label, "Time, 0h 31m")
        XCTAssertEqual(total("distance").label, "Distance, 5.8 mi")
        XCTAssertEqual(total("prs").label, "PRs, 7")
        let tile = any["trainingMonth_1"].firstMatch
        for _ in 0..<8 where !(tile.exists && tile.isHittable) { app.swipeUp() }
        XCTAssertTrue(tile.isHittable)
        XCTAssertTrue(tile.label.hasPrefix("January, 0h 31m, 3 activities"))
        tile.tap()
        for _ in 0..<8 where !app.segmentedControls["trainingViewPicker"].isHittable { app.swipeDown() }
        let weeks = app.segmentedControls["trainingViewPicker"].buttons["Weeks"]
        _ = weeks.waitForExistence(timeout: 3)
        let selected = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isSelected == true"), object: weeks)
        XCTAssertEqual(XCTWaiter().wait(for: [selected], timeout: 10), .completed, "tile tap did not return to the weekly log")
        XCTAssertTrue(any["trainingMonthPicker"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["trainingMonthPicker"].label.contains("January") || app.buttons["trainingMonthPicker"].value as? String == "January")
        XCTAssertTrue(total("activities").waitForExistence(timeout: 15))
        XCTAssertEqual(total("activities").label, "Activities, 3")
        // List rows below the fold are not instantiated; scroll until the ride 5 bubble appears.
        for _ in 0..<8 where !bubble.exists { app.swipeUp() }
        XCTAssertTrue(bubble.exists)
    }

    /// Library power curve and the activity's power section, from the synthetic server
    /// (three rides with power and a fictional 220 W cycling FTP).
    @MainActor
    func testSimulatorPowerCurveAndActivitySection() throws {
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        let any = app.descendants(matching: .any)
        app.tabBars.buttons["Training"].tap()
        XCTAssertTrue(app.staticTexts["Training trends"].waitForExistence(timeout: 15))
        let link = app.buttons["powerLink"].firstMatch
        for _ in 0..<6 where !(link.exists && link.isHittable) { app.swipeUp() }
        XCTAssertTrue(link.isHittable)
        link.tap()
        XCTAssertTrue(app.navigationBars["Power"].waitForExistence(timeout: 10))
        XCTAssertTrue(any["powerCurveChart"].firstMatch.waitForExistence(timeout: 15))
        let curve = XCTAttachment(screenshot: app.screenshot()); curve.name = "power-curve"; curve.lifetime = .keepAlways; add(curve)
        let ftp = any.matching(NSPredicate(format: "label CONTAINS '220 W'")).firstMatch
        for _ in 0..<6 where !ftp.exists { app.swipeUp() }
        XCTAssertTrue(ftp.exists)
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.staticTexts["3 activities"].waitForExistence(timeout: 10))
        app.staticTexts["Demo ride 5 — synthetic"].tap()
        XCTAssertTrue(any["activityHeadline"].waitForExistence(timeout: 15))
        let weighted = any["weightedPower"].firstMatch
        for _ in 0..<15 where !(weighted.exists && weighted.isHittable) { app.swipeUp() }
        XCTAssertTrue(weighted.exists)
        app.swipeUp()
        let section = XCTAttachment(screenshot: app.screenshot()); section.name = "power-section"; section.lifetime = .keepAlways; add(section)
        let zone = any.matching(NSPredicate(format: "label BEGINSWITH 'Zone 1'")).firstMatch
        XCTAssertTrue(zone.waitForExistence(timeout: 5))
    }

    /// Race predictions and pace zones open from Training. The synthetic rides support none,
    /// so this covers the empty state and the layout.
    @MainActor
    func testSimulatorPaceScreen() throws {
        let server = ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"] ?? "http://127.0.0.1:8765"
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        app.tabBars.buttons["Training"].tap()
        let link = app.buttons["paceLink"].firstMatch
        for _ in 0..<6 where !(link.exists && link.isHittable) { app.swipeUp() }
        link.tap()
        XCTAssertTrue(app.navigationBars["Pace"].waitForExistence(timeout: 10))
        let any = app.descendants(matching: .any)
        XCTAssertTrue(any.matching(NSPredicate(format: "label CONTAINS 'Half marathon'")).firstMatch.waitForExistence(timeout: 15))
        let shot = XCTAttachment(screenshot: app.screenshot()); shot.name = "pace"; shot.lifetime = .keepAlways; add(shot)
    }
}

extension SkritaUITests {
    @MainActor
    func testSimulatorBackcountryTour() throws {
        guard ProcessInfo.processInfo.environment["SKRITA_TOUR_DEMO"] == "1" else {
            throw XCTSkip("Requires the synthetic tour fixture")
        }
        continueAfterFailure = false
        let server = try XCTUnwrap(ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"])
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.descendants(matching: .any)["homeThisWeekCard"].firstMatch.waitForExistence(timeout: 12))
        app.tabBars.buttons["Activities"].tap()
        let title = app.staticTexts["Backcountry Skiing"]
        XCTAssertTrue(title.waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts["alpine_skiing activity"].exists)
        XCTAssertTrue(app.staticTexts["Climbed"].exists)
        let feed = XCTAttachment(screenshot: app.screenshot())
        feed.name = "Backcountry feed"
        feed.lifetime = .keepAlways
        add(feed)
        title.tap()
        XCTAssertTrue(app.navigationBars["Activity"].waitForExistence(timeout: 10))
        XCTAssertTrue(title.waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts["alpine_skiing activity"].exists)
        let legs = app.buttons["View all legs"]
        for _ in 0..<7 where !legs.isHittable { app.swipeUp() }
        XCTAssertTrue(legs.isHittable)
        let profile = XCTAttachment(screenshot: app.screenshot())
        profile.name = "Backcountry terrain"
        profile.lifetime = .keepAlways
        add(profile)
        legs.tap()
        XCTAssertTrue(app.descendants(matching: .any)["terrainCard"].firstMatch.exists)
        app.tabBars.buttons["Settings"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["skritaVersion"].firstMatch.waitForExistence(timeout: 10))
    }

    @MainActor
    func testSimulatorGarminAndCompactFeed() throws {
        guard ProcessInfo.processInfo.environment["SKRITA_GARMIN_DEMO"] == "1" else {
            throw XCTSkip("Requires the dedicated synthetic Garmin demo")
        }
        let server = try XCTUnwrap(ProcessInfo.processInfo.environment["SKRITA_UITEST_URL"])
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", server]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        let trend = app.buttons["homeGarminTrends"]
        for _ in 0..<4 where !trend.isHittable { app.swipeUp() }
        XCTAssertTrue(trend.isHittable)
        trend.tap()
        let chart = app.descendants(matching: .any)["garminTrendsChart"].firstMatch
        XCTAssertTrue(chart.waitForExistence(timeout: 15))
        func shot(_ name: String) {
            let attachment = XCTAttachment(screenshot: app.screenshot())
            attachment.name = name
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        shot("Garmin trends")
        XCTAssertFalse(app.descendants(matching: .any)["garminTrendsMetric"].exists)
        let ranges = app.segmentedControls["garminRange"]
        XCTAssertTrue(ranges.buttons["28D"].isSelected)
        ranges.buttons["3Y"].tap()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Monthly averages'")).firstMatch.waitForExistence(timeout: 10))
        shot("Three year trends")
        ranges.buttons["All"].tap()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Quarterly averages'")).firstMatch.waitForExistence(timeout: 10))
        shot("Full history")
        ranges.buttons["28D"].tap()
        app.buttons["Previous 28 days"].tap()
        XCTAssertTrue(chart.waitForExistence(timeout: 10))
        let overnight = app.staticTexts["Overnight HRV"]
        for _ in 0..<12 where !overnight.isHittable { app.swipeUp() }
        XCTAssertTrue(overnight.isHittable)
        shot("All Garmin trends")
        app.tabBars.buttons["Training"].tap()
        let trainingRange = app.segmentedControls["trainingRange"]
        XCTAssertTrue(trainingRange.waitForExistence(timeout: 10))
        trainingRange.buttons["All"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["trainingChart"].firstMatch.waitForExistence(timeout: 12))
        shot("Training history")
        app.tabBars.buttons["Activities"].tap()
        let title = app.staticTexts["Demo ride 5 — synthetic"]
        XCTAssertTrue(title.waitForExistence(timeout: 15))
        let menu = app.buttons["activityFeedLayout"]
        menu.tap()
        app.buttons["Compact"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityCardMap"].firstMatch.waitForNonExistence(timeout: 8))
        shot("Compact feed")
        menu.tap()
        app.buttons["Full"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["activityCardMap"].firstMatch.waitForExistence(timeout: 10))
        title.tap()
        let terrain = app.descendants(matching: .any)["terrainCard"].firstMatch
        for _ in 0..<6 where !terrain.exists { app.swipeUp() }
        XCTAssertTrue(terrain.exists)
        let grit = app.staticTexts["Grit"]
        for _ in 0..<4 where !grit.isHittable { app.swipeUp() }
        XCTAssertTrue(grit.exists)
        shot("Terrain and Garmin")
    }
}
