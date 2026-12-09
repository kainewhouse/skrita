import XCTest

final class SkritaUITests: XCTestCase {
    @MainActor
    func testDemoNavigation() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-demo"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Fictional demo"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["3 activities"].exists)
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

    @MainActor
    func testSimulatorConnectsToRunningDemoServer() throws {
        // Run with the isolated synthetic backend on port 8765; no user account.
        let app = XCUIApplication()
        app.launchArguments = ["--uitest-server", "http://127.0.0.1:8765"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.staticTexts["3 activities"].exists)
        app.tabBars.buttons["Settings"].tap()
        XCTAssertTrue(app.staticTexts["Garmin sync: not connected"].exists)
        app.terminate()
        // A new process restores connection credentials/configuration and cached data.
        app.launchArguments = []
        app.launch()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 30))
        XCTAssertTrue(app.staticTexts["3 activities"].exists)
    }
}
