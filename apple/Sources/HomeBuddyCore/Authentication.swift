import Foundation
import CryptoKit
import Security

public struct PKCE: Sendable {
    public let verifier: String
    public let state: String
    public var challenge: String { Self.base64(Data(SHA256.hash(data: Data(verifier.utf8)))) }

    public init() throws {
        verifier = try Self.random()
        state = try Self.random()
    }
    private static func random() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        guard status == errSecSuccess else { throw ClientError.authCallback }
        return base64(Data(bytes))
    }
    public static func base64(_ data: Data) -> String {
        data.base64EncodedString().replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }
    public func authorizeURL(_ config: AppConfiguration) throws -> URL {
        let config = try config.validated()
        var url = URLComponents(string: config.cognitoDomain)!
        url.path = "/oauth2/authorize"
        url.queryItems = [URLQueryItem(name: "response_type", value: "code"),
            .init(name: "client_id", value: config.clientId), .init(name: "redirect_uri", value: AppConfiguration.callback.absoluteString),
            .init(name: "scope", value: "openid email"), .init(name: "state", value: state),
            .init(name: "code_challenge_method", value: "S256"), .init(name: "code_challenge", value: challenge)]
        return url.url!
    }
    public func code(from callback: URL) throws -> String {
        guard callback.scheme == AppConfiguration.callback.scheme, callback.host == AppConfiguration.callback.host,
              callback.path == AppConfiguration.callback.path, callback.fragment == nil,
              callback.user == nil, callback.password == nil, callback.port == nil,
              let parts = URLComponents(url: callback, resolvingAgainstBaseURL: false) else { throw ClientError.authCallback }
        let values = parts.queryItems ?? []
        guard values.filter({ $0.name == "state" }).count == 1,
              values.first(where: { $0.name == "state" })?.value == state,
              !values.contains(where: { $0.name == "error" }),
              values.filter({ $0.name == "code" }).count == 1,
              let code = values.first(where: { $0.name == "code" })?.value, !code.isEmpty else { throw ClientError.authCallback }
        return code
    }
}

public struct Tokens: Decodable, Sendable {
    public let accessToken: String
    public let idToken: String
    public let refreshToken: String?
    public let expiresIn: Int
    public let tokenType: String
    // Used only to bind a pending deletion retry to its original login. API
    // authorization still validates the signed access token on the backend.
    public var subject: String? {
        let parts = idToken.split(separator: ".")
        guard parts.count == 3 else { return nil }
        var encoded = String(parts[1]).replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        encoded += String(repeating: "=", count: (4 - encoded.count % 4) % 4)
        guard let data = Data(base64Encoded: encoded), let claims = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return nil }
        return claims["sub"] as? String
    }
}

public struct CognitoClient: Sendable {
    let configuration: AppConfiguration
    let http: HTTPClient
    public init(configuration: AppConfiguration, http: HTTPClient = HTTPClient()) {
        self.configuration = configuration; self.http = http
    }
    public func exchange(code: String, verifier: String) async throws -> Tokens {
        try await token(["grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                         "redirect_uri": AppConfiguration.callback.absoluteString])
    }
    public func refresh(_ refreshToken: String) async throws -> Tokens {
        try await token(["grant_type": "refresh_token", "refresh_token": refreshToken])
    }
    private func token(_ values: [String: String]) async throws -> Tokens {
        var values = values
        values["client_id"] = configuration.clientId
        var form = URLComponents()
        form.queryItems = values.sorted(by: { $0.key < $1.key }).map { URLQueryItem(name: $0.key, value: $0.value) }
        // A literal + must be escaped in application/x-www-form-urlencoded.
        let body = Data((form.percentEncodedQuery ?? "").replacingOccurrences(of: "+", with: "%2B").utf8)
        let url = URL(string: configuration.cognitoDomain)!.appendingPathComponent("oauth2/token")
        let data = try await http.send(url, method: "POST", body: body, contentType: "application/x-www-form-urlencoded")
        let tokens = try APIJSON.decoder().decode(Tokens.self, from: data)
        guard !tokens.accessToken.isEmpty, !tokens.idToken.isEmpty, tokens.expiresIn > 0,
              tokens.tokenType.lowercased() == "bearer" else { throw ClientError.invalidResponse }
        return tokens
    }
    public func revoke(_ refreshToken: String) async {
        var form = URLComponents()
        form.queryItems = [.init(name: "client_id", value: configuration.clientId), .init(name: "token", value: refreshToken)]
        _ = try? await http.send(URL(string: configuration.cognitoDomain)!.appendingPathComponent("oauth2/revoke"),
                                 method: "POST", body: Data((form.percentEncodedQuery ?? "").replacingOccurrences(of: "+", with: "%2B").utf8),
                                 contentType: "application/x-www-form-urlencoded")
    }
}

public protocol TokenVault: Sendable {
    func read() throws -> String?
    func save(_ refreshToken: String) throws
    func clear() throws
}

public struct KeychainVault: TokenVault {
    private let account: String
    public init(account: String) { self.account = account }
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "chat.homebuddy.apple.refresh", kSecAttrAccount as String: account]
    }
    public func read() throws -> String? {
        var query = self.query
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data, let value = String(data: data, encoding: .utf8) else {
            throw ClientError.keychain(status)
        }
        return value
    }
    public func save(_ refreshToken: String) throws {
        let data = Data(refreshToken.utf8)
        let status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecItemNotFound {
            var query = self.query
            query[kSecValueData as String] = data
            query[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
            let added = SecItemAdd(query as CFDictionary, nil)
            guard added == errSecSuccess else { throw ClientError.keychain(added) }
        } else if status != errSecSuccess { throw ClientError.keychain(status) }
    }
    public func clear() throws {
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw ClientError.keychain(status) }
    }
}
