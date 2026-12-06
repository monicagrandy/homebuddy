import Foundation
import HomeBuddyCore

struct CheckFailure: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}
func check(_ condition: @autoclosure () throws -> Bool, _ message: String) throws {
    if try !condition() { throw CheckFailure(message: message) }
}

final class MemoryVault: TokenVault, @unchecked Sendable {
    private let lock = NSLock()
    private var token: String?
    private var writes = 0
    init(_ token: String? = nil) { self.token = token }
    func read() throws -> String? { lock.withLock { token } }
    func save(_ value: String) throws { lock.withLock { token = value; writes += 1 } }
    func clear() throws { lock.withLock { token = nil } }
    var saveCount: Int { lock.withLock { writes } }
}
actor Gate {
    var continuation: CheckedContinuation<Void, Never>?
    var opened = false
    func wait() async {
        if opened { return }
        await withCheckedContinuation { continuation = $0 }
    }
    func open() { opened = true; continuation?.resume(); continuation = nil }
}
struct Reply: Sendable {
    var status = 200
    var body: String
    var gate: Gate? = nil
}
actor StubTransport: HTTPTransport {
    private var replies: [String: [Reply]]
    private var captured: [URLRequest] = []
    init(_ replies: [String: [Reply]]) { self.replies = replies }
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        captured.append(request)
        let path = request.url!.path
        guard var queue = replies[path], !queue.isEmpty else { throw URLError(.notConnectedToInternet) }
        let reply = queue.removeFirst()
        replies[path] = queue
        if let gate = reply.gate { await gate.wait() }
        return (Data(reply.body.utf8), HTTPURLResponse(url: request.url!, statusCode: reply.status, httpVersion: nil, headerFields: nil)!)
    }
    func requests(_ path: String) -> [URLRequest] { captured.filter { $0.url?.path == path } }
    func waitForRequest(_ path: String) async throws {
        for _ in 0..<200 {
            if captured.contains(where: { $0.url?.path == path }) { return }
            try await Task.sleep(for: .milliseconds(5))
        }
        throw CheckFailure(message: "Timed out waiting for \(path)")
    }
}

let configuration = AppConfiguration(apiUrl: "https://api.example.com", cognitoDomain: "https://login.example.com", clientId: "public123")
let profileJSON = #"{"id":1,"email":"owner@example.com","display_name":"Owner"}"#
func tokens(_ access: String, refresh: String? = "rotated", expires: Int = 3600, subject: String? = nil) -> String {
    let identity = subject.map { "header.\(PKCE.base64(try! JSONSerialization.data(withJSONObject: ["sub": $0]))).signature" } ?? "signed-id-token"
    var values: [String: Any] = ["access_token": access, "id_token": identity, "expires_in": expires, "token_type": "Bearer"]
    if let refresh { values["refresh_token"] = refresh }
    return String(data: try! JSONSerialization.data(withJSONObject: values), encoding: .utf8)!
}
func session(_ transport: StubTransport, vault: MemoryVault) -> AuthSession {
    AuthSession(configuration: configuration, http: HTTPClient(transport: transport), vault: vault)
}

@main
struct Checks {
    static func main() async throws {
        let checks: [(String, () async throws -> Void)] = [
            ("OAuth state, PKCE randomness, and callback validation", oauth),
            ("Server configuration and escaped paths", config),
            ("Bootstrap failure cannot persist credentials", bootstrapFailure),
            ("Two requests share one refresh and rotation", concurrentRefresh),
            ("401 refresh replays once with new credentials", retry401),
            ("Rejected refresh clears the saved session", rejectedRefresh),
            ("Offline restore preserves the refresh token", offline),
            ("Late refresh cannot revive a signed-out session", lateRefresh),
            ("Late login cannot persist after sign-out", lateLogin),
            ("An old 401 cannot replay a write as another user", late401),
            ("A second 401 ends the session without further retries", double401),
            ("Pending account deletion survives restart without recreating a profile", pendingDeletion),
            ("Conflicts and network failures do not retry mutations", mutationFailure),
            ("Multipart upload and calendar dates", uploadAndDates),
            ("Swift models decode the real backend contract", contracts),
        ]
        for (name, operation) in checks {
            do { try await operation(); print("PASS \(name)") }
            catch { print("FAIL \(name): \(error.localizedDescription)"); throw error }
        }
        print("\(checks.count) native core checks passed.")
    }
    static func oauth() async throws {
        let flow = try PKCE(), other = try PKCE()
        try check(flow.verifier.count == 43 && flow.challenge.count == 43, "PKCE must use 256 random bits")
        try check(flow.verifier != other.verifier && flow.state != other.state, "Each login needs fresh randomness")
        let url = try flow.authorizeURL(configuration)
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)!.queryItems!
        try check(query.contains(.init(name: "code_challenge_method", value: "S256")), "S256 is required")
        let callback = "homebuddy://auth/callback?state=\(flow.state)&code=code123"
        try check(try flow.code(from: URL(string: callback)!) == "code123", "Valid callback rejected")
        for invalid in [callback.replacingOccurrences(of: flow.state, with: "wrong"), callback + "&code=other",
                        callback.replacingOccurrences(of: "/callback", with: "/other"), callback.replacingOccurrences(of: "://auth", with: "://evil"), callback + "&error=denied"] {
            do { _ = try flow.code(from: URL(string: invalid)!); throw CheckFailure(message: "Untrusted callback accepted") }
            catch is ClientError {}
        }
    }
    static func config() async throws {
        _ = try configuration.validated()
        _ = try AppConfiguration.hosted.validated()
        try check(AppConfiguration.hosted.apiUrl == "https://api.homebuddy.chat", "The app must use the deployed API by default")
        for url in ["http://localhost:8000", "http://127.0.0.1:8765", "http://example.com", "https://user:password@example.com", "https://example.com?token=secret", "file:///tmp/api"] {
            do { _ = try AppConfiguration(apiUrl: url, cognitoDomain: configuration.cognitoDomain, clientId: "public123").validated(); throw CheckFailure(message: "Unsafe API URL accepted") }
            catch is ClientError {}
        }
        let url = try configuration.apiURL(["documents", "manual/other?query", "file"], query: [.init(name: "household_id", value: "1")])
        try check(url.absoluteString.contains("manual%2Fother%3Fquery"), "Document ID escaped incorrectly")
        try check(configuration.vaultAccount != AppConfiguration(apiUrl: "https://other.example.com", cognitoDomain: configuration.cognitoDomain, clientId: "public123").vaultAccount, "Tokens must be isolated between servers")
    }
    static func bootstrapFailure() async throws {
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("access"))], "/v1/auth/bootstrap": [.init(status: 403, body: #"{"detail":"Beta access required"}"#)]])
        let vault = MemoryVault()
        do { _ = try await session(transport, vault: vault).signIn(code: "code", verifier: "verifier"); throw CheckFailure(message: "Forbidden bootstrap succeeded") }
        catch let error as ClientError { try check(error.status == 403, "Expected beta rejection") }
        try check(try vault.read() == nil, "A failed login saved credentials")
        let requests = await transport.requests("/oauth2/token")
        let form = String(data: requests[0].httpBody!, encoding: .utf8)!
        try check(form.contains("code_verifier=verifier") && !form.contains("client_secret"), "Native exchange must use public PKCE")
    }
    static func concurrentRefresh() async throws {
        let gate = Gate()
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("fresh"), gate: gate)],
            "/v1/households": [.init(body: "[]"), .init(body: "[]")]])
        let vault = MemoryVault("old")
        let auth = session(transport, vault: vault)
        async let first = auth.data(["v1", "households"])
        async let second = auth.data(["v1", "households"])
        try await transport.waitForRequest("/oauth2/token")
        await gate.open()
        _ = try await (first, second)
        let requests = await transport.requests("/oauth2/token")
        try check(requests.count == 1 && vault.saveCount == 1, "Concurrent refresh rotated more than once")
        try check(try vault.read() == "rotated", "Rotated refresh token wasn't stored")
    }
    static func retry401() async throws {
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("first")), .init(body: tokens("second", refresh: "new-refresh"))],
            "/v1/auth/bootstrap": [.init(body: profileJSON)], "/v1/households": [.init(status: 401, body: "{}"), .init(body: "[]")]])
        let vault = MemoryVault("old")
        let auth = session(transport, vault: vault)
        _ = try await auth.restore()
        _ = try await auth.data(["v1", "households"])
        let calls = await transport.requests("/v1/households")
        try check(calls.count == 2 && calls[0].value(forHTTPHeaderField: "Authorization") == "Bearer first" && calls[1].value(forHTTPHeaderField: "Authorization") == "Bearer second", "401 retry must use the renewed access token")
    }
    static func rejectedRefresh() async throws {
        let transport = StubTransport(["/oauth2/token": [.init(status: 400, body: #"{"error":"invalid_grant"}"#)]])
        let vault = MemoryVault("expired")
        do { _ = try await session(transport, vault: vault).restore(); throw CheckFailure(message: "Invalid refresh succeeded") }
        catch let error as ClientError { try check(error == .signedOut, "Expected signed-out state") }
        try check(try vault.read() == nil, "Rejected refresh token retained")
    }
    static func offline() async throws {
        let vault = MemoryVault("keep-me")
        do { _ = try await session(StubTransport([:]), vault: vault).restore(); throw CheckFailure(message: "Expected offline error") }
        catch is URLError {}
        try check(try vault.read() == "keep-me", "A temporary network failure erased the session")
    }
    static func lateRefresh() async throws {
        let gate = Gate()
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("late"), gate: gate)]])
        let vault = MemoryVault("old")
        let auth = session(transport, vault: vault)
        let restore = Task { try await auth.restore() }
        try await transport.waitForRequest("/oauth2/token")
        try await auth.signOut()
        await gate.open()
        do { _ = try await restore.value; throw CheckFailure(message: "Late refresh restored signed-out account") }
        catch let error as ClientError { try check(error == .changedSession, "Expected stale-session rejection") }
        try check(try vault.read() == nil, "Late refresh persisted a token after logout")
    }
    static func lateLogin() async throws {
        let gate = Gate()
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("late"), gate: gate)], "/v1/auth/bootstrap": [.init(body: profileJSON)]])
        let vault = MemoryVault()
        let auth = session(transport, vault: vault)
        let login = Task { try await auth.signIn(code: "code", verifier: "verifier") }
        try await transport.waitForRequest("/oauth2/token")
        try await auth.signOut()
        await gate.open()
        do { _ = try await login.value; throw CheckFailure(message: "Late sign-in revived the session") }
        catch let error as ClientError { try check(error == .changedSession, "Expected stale login rejection") }
        try check(try vault.read() == nil, "Late login persisted credentials")
    }
    static func mutationFailure() async throws {
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("access"))], "/v1/auth/bootstrap": [.init(body: profileJSON)],
            "/v1/item": [.init(status: 409, body: #"{"detail":"This item changed"}"#)]])
        let auth = session(transport, vault: MemoryVault("saved"))
        _ = try await auth.restore()
        do { _ = try await auth.data(["v1", "item"], method: "PATCH", body: APIJSON.body(["version": 1])); throw CheckFailure(message: "Conflict wasn't surfaced") }
        catch let error as ClientError { try check(error.status == 409, "Conflict was hidden") }
        let conflictCalls = await transport.requests("/v1/item")
        try check(conflictCalls.count == 1, "Conflict was automatically replayed")
        do { _ = try await auth.data(["v1", "new"], method: "POST", body: APIJSON.body(["title": "New"])); throw CheckFailure(message: "Expected network failure") }
        catch is URLError {}
        let failedCalls = await transport.requests("/v1/new")
        try check(failedCalls.count == 1, "Ambiguous creation was retried")
    }
    static func pendingDeletion() async throws {
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("restored", subject: "original")),
            .init(body: tokens("wrong-user", subject: "other")), .init(body: tokens("correct-user", refresh: "correct-session", subject: "original"))]])
        let vault = MemoryVault("original-session")
        let auth = session(transport, vault: vault)
        try await auth.restoreForAccountDeletion(subject: "original")
        do {
            try await auth.signInForAccountDeletion(code: "wrong-user", verifier: "v", subject: "original")
            throw CheckFailure(message: "Deletion retry accepted a different account")
        } catch let error as ClientError { try check(error.status == 403, "Wrong user should be refused") }
        try check(try vault.read() == "rotated", "Wrong user replaced the original deletion session")
        try await auth.signInForAccountDeletion(code: "correct-user", verifier: "v", subject: "original")
        try check(try vault.read() == "correct-session", "Original user couldn't resume deletion")
        let bootstrapCalls = await transport.requests("/v1/auth/bootstrap")
        try check(bootstrapCalls.isEmpty, "Pending deletion recreated the deleted local profile")
    }
    static func late401() async throws {
        let gate = Gate()
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("old")), .init(body: tokens("new", refresh: "new-session"))],
            "/v1/auth/bootstrap": [.init(body: profileJSON), .init(body: #"{"id":2,"email":"other@example.com","display_name":"Other"}"#)],
            "/v1/item": [.init(status: 401, body: "{}", gate: gate)]])
        let vault = MemoryVault("saved")
        let auth = session(transport, vault: vault)
        _ = try await auth.restore()
        let oldRequest = Task { try await auth.data(["v1", "item"], method: "DELETE") }
        try await transport.waitForRequest("/v1/item")
        try await auth.signOut()
        _ = try await auth.signIn(code: "new-user", verifier: "verifier")
        await gate.open()
        do { _ = try await oldRequest.value; throw CheckFailure(message: "Old user request completed under a new session") }
        catch let error as ClientError { try check(error == .changedSession, "Old 401 didn't reject the changed session") }
        let calls = await transport.requests("/v1/item")
        try check(calls.count == 1, "Old write was replayed as the newly signed-in user")
        try check(try vault.read() == "new-session", "Old request destroyed the new user's credentials")
    }
    static func double401() async throws {
        let transport = StubTransport(["/oauth2/token": [.init(body: tokens("first")), .init(body: tokens("second"))],
            "/v1/auth/bootstrap": [.init(body: profileJSON)],
            "/v1/item": [.init(status: 401, body: "{}"), .init(status: 401, body: "{}")]])
        let vault = MemoryVault("saved")
        let auth = session(transport, vault: vault)
        _ = try await auth.restore()
        do { _ = try await auth.data(["v1", "item"]); throw CheckFailure(message: "Unauthorized session survived") }
        catch let error as ClientError { try check(error == .signedOut, "Session should end after a second rejection") }
        try check(try vault.read() == nil, "Unauthorized credentials remain saved")
        let calls = await transport.requests("/v1/item")
        try check(calls.count == 2, "Unauthorized request retried more than once")
    }
    static func uploadAndDates() async throws {
        let data = try Multipart.pdf(data: Data("%PDF-1.4\ncontent".utf8), name: "Warranty", householdId: 42, boundary: "test-boundary")
        let text = String(data: data, encoding: .utf8)!
        try check(text.contains("name=\"household_id\"\r\n\r\n42") && text.contains("Content-Type: application/pdf"), "Upload lost household or file part")
        do { _ = try Multipart.pdf(data: Data("not-pdf".utf8), name: "Bad", householdId: 42, boundary: "b"); throw CheckFailure(message: "Non-PDF accepted") }
        catch is ClientError {}
        try check(CalendarDate.date("2026-02-30") == nil, "Invalid calendar date accepted")
        try check(CalendarDate.date("2026-12-05").map { CalendarDate.string($0) } == "2026-12-05", "Due date changed day")
    }
    static func contracts() async throws {
        let path = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Fixtures/core.json")
        let root = try JSONSerialization.jsonObject(with: Data(contentsOf: path)) as! [String: Any]
        func decode<T: Decodable>(_ type: T.Type, _ key: String) throws -> T {
            try APIJSON.decoder().decode(type, from: JSONSerialization.data(withJSONObject: root[key]!))
        }
        let todo = try decode(Todo.self, "todo")
        try check(todo.title == "Buy paint" && todo.version == 2 && todo.completed, "Todo contract mismatch")
        try check(try decode(Profile.self, "profile").email == "owner@example.com", "Profile contract mismatch")
        try check(try decode([Household].self, "households").first?.isOwner == true, "Household contract mismatch")
        try check(try decode([Member].self, "members").count == 2, "Membership contract mismatch")
        try check(try decode(SharedList.self, "list").name == "Shopping", "List contract mismatch")
        try check(try decode(Invitation.self, "invitation").token != nil, "Invitation token contract mismatch")
    }
}
