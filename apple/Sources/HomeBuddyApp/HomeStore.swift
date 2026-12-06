import SwiftUI
import HomeBuddyCore

@MainActor
final class HomeStore: ObservableObject {
    enum Section: String, CaseIterable, Identifiable {
        case lists = "Lists", documents = "Documents", household = "Household", account = "Account"
        var id: String { rawValue }
        var symbol: String {
            switch self { case .lists: "checklist"; case .documents: "doc.text"; case .household: "person.2"; case .account: "person.crop.circle" }
        }
    }
    let configuration: AppConfiguration = .hosted
    @Published var profile: Profile?
    @Published var starting = true
    @Published var canRetryRestore = false
    @Published var cleanupRequired = false
    @Published var deletionPending = false
    @Published var busy = false
    @Published var refreshing = false
    @Published var message: String?
    @Published var households: [Household] = []
    @Published var householdId: Int? {
        didSet { if oldValue != householdId { clearWorkspace(); revision = UUID() } }
    }
    @Published var section: Section? = .lists
    @Published var lists: [SharedList] = []
    @Published var members: [Member] = []
    @Published var invitations: [Invitation] = []
    @Published var todos: [Todo] = []
    @Published var documents: [HouseholdDocument] = []
    @Published var documentsUnavailable = false
    @Published var uploadStatus: String?
    @Published var activeListId: Int?
    @Published var lastRefresh: Date?
    @Published var syncIssue: String?
    private(set) var isPreview = false
    @Published var sceneActive = true
    private var connection = UUID()
    private var revision = UUID()
    private var readRevision = 0
    private var started = false
    private var session: AuthSession?
    private var uploadJob: DocumentJob?
    private let browser = BrowserSignIn()
    private let defaults = UserDefaults.standard
    var household: Household? { households.first { $0.id == householdId } }
    var pendingDeletionSubject: String? { defaults.string(forKey: "pendingAccountDeletion.\(configuration.vaultAccount)") }
    var refreshKey: String { "\(connection)-\(householdId ?? 0)-\(section?.rawValue ?? "")-\(profile?.id ?? 0)-\(sceneActive)-\(deletionPending)" }

    func start() async {
        guard !started else { return }
        started = true
        starting = false
        #if DEBUG
        let fixtureURL: URL?
        if let flag = CommandLine.arguments.firstIndex(of: "--preview-fixture"), CommandLine.arguments.count > flag + 1 {
            fixtureURL = URL(fileURLWithPath: CommandLine.arguments[flag + 1])
        } else { fixtureURL = Bundle.main.url(forResource: "VisualCheck", withExtension: "json") }
        if let fixtureURL {
            do {
                let data = try Data(contentsOf: fixtureURL)
                let fixture = try JSONSerialization.jsonObject(with: data) as! [String: Any]
                func decode<T: Decodable>(_ type: T.Type, _ key: String) throws -> T {
                    try APIJSON.decoder().decode(type, from: JSONSerialization.data(withJSONObject: fixture[key]!))
                }
                profile = try decode(Profile.self, "profile")
                households = try decode([Household].self, "households")
                householdId = households.first?.id
                lists = [try decode(SharedList.self, "list")]
                members = try decode([Member].self, "members")
                todos = [try decode(Todo.self, "todo")]
                isPreview = true
                busy = true // Preview is read-only, and never creates a network session.
                return
            } catch { report(error); return }
        }
        #endif
        // Older builds saved local/custom server settings. Hosted releases always
        // use their bundled configuration and never restore those local tokens.
        defaults.removeObject(forKey: "serverConfiguration")
        await restore()
    }
    private func makeSession() -> AuthSession {
        if let session { return session }
        let created = AuthSession(configuration: configuration)
        session = created
        return created
    }
    func restore() async {
        guard !busy else { return }
        busy = true
        starting = true
        defer { busy = false; starting = false }
        let session = makeSession()
        do {
            if defaults.bool(forKey: "pendingSignOut.\(configuration.vaultAccount)") {
                try await session.signOut()
                defaults.removeObject(forKey: "pendingSignOut.\(configuration.vaultAccount)")
                cleanupRequired = false
                return
            }
            if let subject = pendingDeletionSubject {
                try await session.restoreForAccountDeletion(subject: subject)
                profile = .closingAccount(subject: subject)
                deletionPending = true
                section = .account
            } else { profile = try await session.restore() }
            canRetryRestore = false
        } catch {
            cleanupRequired = defaults.bool(forKey: "pendingSignOut.\(configuration.vaultAccount)")
            canRetryRestore = !cleanupRequired && (error as? ClientError) != .signedOut
            report(error)
        }
    }
    func signIn() async {
        guard !busy, !cleanupRequired else { return }
        busy = true
        defer { busy = false }
        do {
            let (code, verifier) = try await browser.signIn(configuration: configuration)
            if let subject = pendingDeletionSubject {
                try await makeSession().signInForAccountDeletion(code: code, verifier: verifier, subject: subject)
                profile = .closingAccount(subject: subject)
                deletionPending = true
                section = .account
            } else { profile = try await makeSession().signIn(code: code, verifier: verifier) }
            canRetryRestore = false
            message = nil
            connection = UUID()
        } catch {
            if (error as NSError).domain == "com.apple.AuthenticationServices.WebAuthenticationSession" && (error as NSError).code == 1 { return }
            report(error)
        }
    }
    func signOut() async {
        guard !busy else { return }
        busy = true
        defaults.set(true, forKey: "pendingSignOut.\(configuration.vaultAccount)")
        resetAccount()
        defer { busy = false }
        do {
            try await makeSession().signOut()
            defaults.removeObject(forKey: "pendingSignOut.\(configuration.vaultAccount)")
            cleanupRequired = false
        } catch { cleanupRequired = true; report(error) }
    }
    private func resetAccount() {
        profile = nil; households = []; householdId = nil; deletionPending = false
        clearWorkspace(); connection = UUID()
    }
    private func clearWorkspace() {
        lists = []; members = []; todos = []; documents = []; invitations = []
        activeListId = nil; uploadJob = nil; uploadStatus = nil; documentsUnavailable = false; lastRefresh = nil
        readRevision += 1
        syncIssue = nil
    }
    func report(_ error: Error) {
        if error is CancellationError || (error as? URLError)?.code == .cancelled { return }
        if (error as? ClientError) == .changedSession { return }
        if (error as? ClientError) == .signedOut { resetAccount() }
        message = error.localizedDescription
    }
    func poll() async {
        guard profile != nil, sceneActive, !deletionPending else { return }
        await refresh()
        while !Task.isCancelled {
            do { try await Task.sleep(for: .seconds(15)) } catch { return }
            guard sceneActive, profile != nil, !deletionPending else { return }
            await refresh(silent: true)
        }
    }
    private func pages<T: Decodable & Sendable>(_ type: T.Type, session: AuthSession, path: [String]) async throws -> [T] {
        var result: [T] = []
        while true {
            try Task.checkCancellation()
            let page = try await session.value([T].self, path, query: [.init(name: "limit", value: "200"), .init(name: "offset", value: "\(result.count)")])
            result += page
            if page.count < 200 { return result }
        }
    }
    func refresh(silent: Bool = false) async {
        guard profile != nil, let session, !deletionPending else { return }
        let account = connection
        let read = readRevision
        refreshing = true
        defer { if account == connection { refreshing = false } }
        do {
            let homes = try await session.value([Household].self, ["v1", "households"])
            guard account == connection, read == readRevision else { return }
            households = homes
            if !homes.contains(where: { $0.id == householdId }) { householdId = homes.first?.id }
            guard let hid = householdId else { return }
            let scope = revision
            let currentRead = readRevision
            let base = ["v1", "households", "\(hid)"]
            async let fetchedLists = pages(SharedList.self, session: session, path: base + ["lists"])
            async let fetchedMembers = session.value([Member].self, base + ["members"])
            let (newLists, newMembers) = try await (fetchedLists, fetchedMembers)
            guard scope == revision, account == connection, currentRead == readRevision else { return }
            lists = newLists; members = newMembers
            if let lid = activeListId {
                if !lists.contains(where: { $0.id == lid }) { activeListId = nil; todos = [] }
                else {
                    let values = try await pages(Todo.self, session: session, path: base + ["lists", "\(lid)", "items"])
                    guard scope == revision, account == connection, currentRead == readRevision, activeListId == lid else { return }
                    todos = values
                }
            }
            if section == .household, household?.isOwner == true {
                let values = try await session.value([Invitation].self, base + ["invitations"])
                guard scope == revision, account == connection, currentRead == readRevision else { return }
                invitations = values
            }
            if section == .documents {
                do {
                    let values = try await session.value([HouseholdDocument].self, ["documents"], query: [.init(name: "household_id", value: "\(hid)")])
                    guard scope == revision, account == connection, currentRead == readRevision else { return }
                    documents = values; documentsUnavailable = false
                    if let jobId = uploadJob?.jobId, uploadJob?.finished == false {
                        do {
                            let job = try await session.value(DocumentJob.self, ["documents", "jobs", jobId])
                            guard scope == revision, account == connection else { return }
                            uploadJob = job
                            uploadStatus = job.status == "failed" ? "Indexing failed. \(job.error ?? "Try uploading again.")" :
                                job.status == "succeeded" ? "Document ready." : "Indexing your document…"
                        } catch let error as ClientError where error.status == 404 {
                            guard scope == revision, account == connection else { return }
                            uploadJob = nil
                            uploadStatus = "The upload status expired. Check the library for your document."
                        }
                    }
                } catch let error as ClientError where error.status == 404 {
                    guard scope == revision else { return }
                    documentsUnavailable = true; documents = []
                }
            }
            lastRefresh = Date()
            syncIssue = nil
            if !silent { message = nil }
        } catch {
            guard account == connection, !(error is CancellationError), (error as? URLError)?.code != .cancelled else { return }
            syncIssue = error.localizedDescription
            if !silent || (error as? ClientError) == .signedOut { report(error) }
        }
    }
    func openList(_ list: SharedList) async {
        guard householdId == list.householdId else { return }
        if isPreview { activeListId = list.id; return }
        if activeListId != list.id { todos = []; activeListId = list.id; readRevision += 1 }
        await refresh()
    }
    private func write<T>(household expected: Int? = nil, operation: (AuthSession) async throws -> T) async throws -> T {
        guard !busy, let session, profile != nil, !deletionPending else { throw ClientError.changedSession }
        if let expected, expected != householdId { throw ClientError.changedSession }
        busy = true; readRevision += 1
        let account = connection; let scope = revision
        defer { busy = false; readRevision += 1 }
        let result = try await operation(session)
        guard account == connection, scope == revision else { throw ClientError.changedSession }
        return result
    }
    private var homePath: [String] { ["v1", "households", "\(householdId ?? 0)"] }
    func agentConnections() async throws -> [AgentConnection] {
        guard let session, let hid = householdId else { throw ClientError.changedSession }
        let scope = revision; let account = connection
        let rows = try await pages(AgentConnection.self, session: session, path: ["v1", "households", "\(hid)", "agent-connections"])
        guard scope == revision, account == connection else { throw ClientError.changedSession }
        return rows
    }
    func connectAgent(name: String, scopes: [String], days: Int) async throws -> AgentConnection {
        let path = homePath + ["agent-connections"]
        return try await write(household: householdId) {
            try await $0.value(AgentConnection.self, path, method: "POST", body: APIJSON.body([
                "name": name, "scopes": scopes, "expires_in_days": days]))
        }
    }
    func revokeAgent(_ agent: AgentConnection) async throws {
        let path = ["v1", "households", "\(agent.householdId)", "agent-connections", agent.id]
        _ = try await write(household: agent.householdId) { try await $0.data(path, method: "DELETE") }
    }
    func agentActivity(_ agent: AgentConnection) async throws -> [AgentActivity] {
        guard let session, householdId == agent.householdId else { throw ClientError.changedSession }
        let scope = revision; let account = connection
        let values = try await session.value([AgentActivity].self,
            ["v1", "households", "\(agent.householdId)", "agent-connections", agent.id, "activity"])
        guard scope == revision, account == connection else { throw ClientError.changedSession }
        return values
    }
    func createHousehold(name: String) async throws {
        let created = try await write { try await $0.value(Household.self, ["v1", "households"], method: "POST", body: APIJSON.body(["name": name])) }
        households.append(created); householdId = created.id
        await refresh()
    }
    func join(token: String) async throws {
        let joined = try await write { try await $0.value(Household.self, ["v1", "invitations", "accept"], method: "POST", body: APIJSON.body(["token": token.trimmingCharacters(in: .whitespacesAndNewlines)])) }
        if !households.contains(where: { $0.id == joined.id }) { households.append(joined) }
        householdId = joined.id
        await refresh()
    }
    func createList(name: String) async throws {
        let path = homePath + ["lists"]
        let created = try await write(household: householdId) { try await $0.value(SharedList.self, path, method: "POST", body: APIJSON.body(["name": name])) }
        lists.append(created)
    }
    func rename(_ list: SharedList, name: String, version: Int) async throws {
        let path = ["v1", "households", "\(list.householdId)", "lists", "\(list.id)"]
        let updated = try await write(household: list.householdId) { try await $0.value(SharedList.self, path, method: "PATCH", body: APIJSON.body(["name": name, "version": version])) }
        lists = lists.map { $0.id == updated.id ? updated : $0 }
    }
    func deleteList(_ list: SharedList) async throws {
        let path = ["v1", "households", "\(list.householdId)", "lists", "\(list.id)"]
        _ = try await write(household: list.householdId) { try await $0.data(path, method: "DELETE", query: [.init(name: "version", value: "\(list.version)")]) }
        lists.removeAll { $0.id == list.id }
        if activeListId == list.id { activeListId = nil; todos = [] }
    }
    func saveTodo(list: SharedList, item: Todo?, title: String, notes: String, dueDate: String?, assignee: Int?, version: Int?) async throws {
        let path = ["v1", "households", "\(list.householdId)", "lists", "\(list.id)", "items"] + (item.map { ["\($0.id)"] } ?? [])
        var values: [String: Any] = ["title": title, "notes": notes.isEmpty ? NSNull() : notes,
            "due_date": dueDate as Any? ?? NSNull(), "assignee_user_id": assignee as Any? ?? NSNull()]
        if let version { values["version"] = version }
        let saved = try await write(household: list.householdId) { try await $0.value(Todo.self, path, method: item == nil ? "POST" : "PATCH", body: APIJSON.body(values)) }
        if activeListId == list.id {
            todos.removeAll { $0.id == saved.id }; todos.append(saved); todos.sort { $0.id < $1.id }
        }
    }
    func toggle(_ item: Todo) async throws {
        let path = ["v1", "households", "\(item.householdId)", "lists", "\(item.listId)", "items", "\(item.id)"]
        let saved = try await write(household: item.householdId) { try await $0.value(Todo.self, path, method: "PATCH", body: APIJSON.body(["version": item.version, "completed": !item.completed])) }
        todos = todos.map { $0.id == saved.id ? saved : $0 }
    }
    func deleteTodo(_ item: Todo) async throws {
        let path = ["v1", "households", "\(item.householdId)", "lists", "\(item.listId)", "items", "\(item.id)"]
        _ = try await write(household: item.householdId) { try await $0.data(path, method: "DELETE", query: [.init(name: "version", value: "\(item.version)")]) }
        todos.removeAll { $0.id == item.id }
    }
    func invite(email: String) async throws -> Invitation {
        let path = homePath + ["invitations"]
        let created = try await write(household: householdId) { try await $0.value(Invitation.self, path, method: "POST", body: APIJSON.body(["email": email])) }
        await refresh()
        return created
    }
    func revoke(_ invitation: Invitation) async throws {
        let path = homePath + ["invitations", "\(invitation.id)"]
        _ = try await write(household: householdId) { try await $0.data(path, method: "DELETE") }
        await refresh()
    }
    func changeMember(_ member: Member, role: String? = nil) async throws {
        let path = homePath + ["members", "\(member.userId)"]
        let body = try role.map { try APIJSON.body(["role": $0]) }
        _ = try await write(household: householdId) { try await $0.data(path, method: role == nil ? "DELETE" : "PATCH", body: body) }
        await refresh()
    }
    func upload(data: Data, name: String, docType: String, key: String) async throws {
        guard let hid = householdId else { throw ClientError.changedSession }
        let boundary = "HomeBuddy-\(UUID().uuidString)"
        let body = try Multipart.pdf(data: data, name: name, householdId: hid, boundary: boundary, docType: docType)
        let response = try await write(household: hid) { try await $0.data(["documents", "jobs"], method: "POST", body: body,
             contentType: "multipart/form-data; boundary=\(boundary)", headers: ["Idempotency-Key": key]) }
        uploadJob = try APIJSON.decoder().decode(DocumentJob.self, from: response)
        uploadStatus = uploadJob?.status == "duplicate" ? "This document is already in your library." : "Upload received. Indexing your document…"
        await refresh()
    }
    func pdf(_ document: HouseholdDocument) async throws -> Data {
        guard let hid = householdId, let session else { throw ClientError.changedSession }
        let scope = revision
        let data = try await session.data(["documents", document.entryId, "file"], query: [.init(name: "household_id", value: "\(hid)")])
        guard scope == revision, data.starts(with: Data("%PDF-".utf8)) else { throw ClientError.invalidResponse }
        return data
    }
    func reindexDocument(_ document: HouseholdDocument) async throws {
        guard let hid = householdId else { throw ClientError.changedSession }
        let path = ["documents", document.entryId, "reindex"]
        uploadJob = try await write(household: hid) {
            try await $0.value(DocumentJob.self, path, method: "POST", query: [.init(name: "household_id", value: "\(hid)")])
        }
        uploadStatus = "Refreshing the redacted index for your agents…"
        await refresh()
    }
    func deleteDocument(_ document: HouseholdDocument) async throws {
        guard let hid = householdId else { throw ClientError.changedSession }
        _ = try await write(household: hid) { try await $0.data(["documents", document.entryId], method: "DELETE", query: [.init(name: "household_id", value: "\(hid)")]) }
        documents.removeAll { $0.id == document.id }
    }
    func deleteAccount() async {
        guard !busy, let session else { return }
        guard let subject = pendingDeletionSubject ?? profile?.cognitoSub else { report(ClientError.invalidResponse); return }
        defaults.set(subject, forKey: "pendingAccountDeletion.\(configuration.vaultAccount)")
        deletionPending = true
        busy = true
        do {
            _ = try await session.data(["v1", "me"], method: "DELETE")
            defaults.removeObject(forKey: "pendingAccountDeletion.\(configuration.vaultAccount)")
            busy = false
            await signOut()
        } catch {
            busy = false
            clearWorkspace(); households = []; householdId = nil; section = .account
            report(error)
        }
    }
}
