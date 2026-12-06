import Foundation

/// Short-lived credentials are memory-only. The refresh token is scoped to this server/client in Keychain.
public actor AuthSession {
    public let configuration: AppConfiguration
    private let http: HTTPClient
    private let cognito: CognitoClient
    private let vault: any TokenVault
    private var credentials: Tokens?
    private var expiry = Date.distantPast
    private var generation = 0
    private var refreshing: (id: UUID, task: Task<Tokens, Error>)?

    public init(configuration: AppConfiguration, http: HTTPClient = HTTPClient(), vault: (any TokenVault)? = nil) {
        self.configuration = configuration
        self.http = http
        self.cognito = CognitoClient(configuration: configuration, http: http)
        self.vault = vault ?? KeychainVault(account: configuration.vaultAccount)
    }
    public func restore() async throws -> Profile? {
        guard try vault.read() != nil else { return nil }
        let epoch = generation
        let tokens = try await freshTokens()
        let profile = try await bootstrap(tokens)
        guard epoch == generation else { throw ClientError.changedSession }
        return profile
    }
    public func signIn(code: String, verifier: String) async throws -> Profile {
        let epoch = beginSignIn()
        let tokens = try await cognito.exchange(code: code, verifier: verifier)
        return try await finishSignIn(tokens, epoch: epoch)
    }
    private func beginSignIn() -> Int {
        generation += 1
        refreshing?.task.cancel()
        refreshing = nil
        credentials = nil
        expiry = .distantPast
        return generation
    }
    private func finishSignIn(_ tokens: Tokens, epoch: Int) async throws -> Profile {
        guard epoch == generation else { throw ClientError.changedSession }
        let profile = try await bootstrap(tokens)
        guard epoch == generation else { throw ClientError.changedSession }
        guard let refresh = tokens.refreshToken, !refresh.isEmpty else { throw ClientError.invalidResponse }
        try vault.save(refresh)
        credentials = tokens
        expiry = Date().addingTimeInterval(TimeInterval(tokens.expiresIn))
        return profile
    }
    public func restoreForAccountDeletion(subject: String) async throws {
        let tokens = try await freshTokens()
        guard tokens.subject == subject else {
            throw ClientError.http(403, "Sign in with the original account to finish its deletion.")
        }
    }
    public func signInForAccountDeletion(code: String, verifier: String, subject: String) async throws {
        let epoch = beginSignIn()
        let tokens = try await cognito.exchange(code: code, verifier: verifier)
        try finishDeletionSignIn(tokens, epoch: epoch, subject: subject)
    }
    private func finishDeletionSignIn(_ tokens: Tokens, epoch: Int, subject: String) throws {
        guard epoch == generation else { throw ClientError.changedSession }
        guard tokens.subject == subject else {
            throw ClientError.http(403, "Sign in with the original account to finish its deletion. No other account was changed.")
        }
        guard let refresh = tokens.refreshToken, !refresh.isEmpty else { throw ClientError.invalidResponse }
        try vault.save(refresh)
        credentials = tokens
        expiry = Date().addingTimeInterval(TimeInterval(tokens.expiresIn))
        // Do not bootstrap: it would recreate a profile already deleted locally.
    }
    private func bootstrap(_ tokens: Tokens) async throws -> Profile {
        let data = try await http.send(configuration.apiURL(["v1", "auth", "bootstrap"]), method: "POST",
                                       body: APIJSON.body(["id_token": tokens.idToken, "access_token": tokens.accessToken]))
        return try APIJSON.decoder().decode(Profile.self, from: data)
    }
    private func freshTokens(rejected: String? = nil) async throws -> Tokens {
        if let tokens = credentials, expiry.timeIntervalSinceNow > 60,
           rejected == nil || rejected != tokens.accessToken { return tokens }
        let epoch = generation
        if refreshing == nil {
            guard let refresh = try vault.read() else { throw ClientError.signedOut }
            let cognito = self.cognito
            refreshing = (UUID(), Task { try await cognito.refresh(refresh) })
        }
        let flight = refreshing!
        do {
            let tokens = try await flight.task.value
            guard epoch == generation else { throw ClientError.changedSession }
            // Another waiter may have committed this rotation already. Never
            // replace a newer flight's credentials with an older task's result.
            if refreshing?.id != flight.id {
                return try await freshTokens(rejected: rejected)
            }
            // Save rotation before further network calls; a temporary API outage must not lose it.
            if let refresh = tokens.refreshToken { try vault.save(refresh) }
            credentials = tokens
            expiry = Date().addingTimeInterval(TimeInterval(tokens.expiresIn))
            refreshing = nil
            return tokens
        } catch {
            guard epoch == generation else { throw ClientError.changedSession }
            if refreshing?.id != flight.id { throw error }
            refreshing = nil
            if let error = error as? ClientError, [400, 401].contains(error.status ?? 0) {
                credentials = nil
                try vault.clear()
                throw ClientError.signedOut
            }
            throw error
        }
    }
    public func data(_ path: [String], method: String = "GET", body: Data? = nil,
                     query: [URLQueryItem] = [], contentType: String = "application/json",
                     headers: [String: String] = [:]) async throws -> Data {
        let epoch = generation
        let url = try configuration.apiURL(path, query: query)
        let token = try await freshTokens().accessToken
        guard epoch == generation else { throw ClientError.changedSession }
        let result: Data
        do {
            result = try await http.send(url, method: method, body: body, token: token, contentType: contentType, headers: headers)
        } catch let error as ClientError where error.status == 401 {
            guard epoch == generation else { throw ClientError.changedSession }
            let renewed = try await freshTokens(rejected: token).accessToken
            guard epoch == generation else { throw ClientError.changedSession }
            do {
                result = try await http.send(url, method: method, body: body, token: renewed, contentType: contentType, headers: headers)
            } catch let error as ClientError where error.status == 401 {
                guard epoch == generation else { throw ClientError.changedSession }
                try signOutLocally()
                throw ClientError.signedOut
            }
        }
        guard epoch == generation else { throw ClientError.changedSession }
        return result
    }
    public func value<T: Decodable & Sendable>(_ type: T.Type, _ path: [String], method: String = "GET",
                                              body: Data? = nil, query: [URLQueryItem] = []) async throws -> T {
        try APIJSON.decoder().decode(type, from: await data(path, method: method, body: body, query: query))
    }
    public func signOut() async throws {
        let saved = try? vault.read()
        try signOutLocally()
        if let saved {
            let cognito = self.cognito
            Task { await cognito.revoke(saved) }
        }
    }
    private func signOutLocally() throws {
        generation += 1
        refreshing?.task.cancel()
        refreshing = nil
        credentials = nil
        expiry = .distantPast
        try vault.clear()
    }
}
