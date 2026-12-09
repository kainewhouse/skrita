import XCTest
@testable import Skrita

final class KeychainTests: XCTestCase {
    func testPrivateCredentialRoundTripAndRemoval() throws {
        // Runs in the isolated synthetic simulator application, never a user's phone.
        let token = "synthetic-test-credential-" + UUID().uuidString
        defer { try? KeychainStore.clear() }
        try KeychainStore.save(token)
        XCTAssertEqual(try KeychainStore.read(), token)
        let rotated = token + "-rotated"
        try KeychainStore.save(rotated)
        XCTAssertEqual(try KeychainStore.read(), rotated)
        try KeychainStore.clear()
        XCTAssertEqual(try KeychainStore.read(), "")
    }
}
