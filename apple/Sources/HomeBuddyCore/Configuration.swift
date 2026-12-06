import Foundation
import CryptoKit

public struct AppConfiguration: Codable, Equatable, Sendable {
    public var apiUrl: String
    public var cognitoDomain: String
    public var clientId: String
    // Shared first-party public mobile client; this callback is already registered
    // in the deployed Cognito client used by HomeBuddy for Android.
    public static let callback = URL(string: "homebuddy://auth/callback")!
    public static let hosted = AppConfiguration()

    public init(apiUrl: String = "https://api.homebuddy.chat",
                cognitoDomain: String = "https://us-east-2nsnhvetbq.auth.us-east-2.amazoncognito.com",
                clientId: String = "q04326o6uiab7tlkoqtq68knb") {
        self.apiUrl = apiUrl; self.cognitoDomain = cognitoDomain; self.clientId = clientId
    }
    public func validated() throws -> Self {
        let result = Self(apiUrl: apiUrl.trimmingCharacters(in: .whitespacesAndNewlines),
                          cognitoDomain: cognitoDomain.trimmingCharacters(in: .whitespacesAndNewlines),
                          clientId: clientId.trimmingCharacters(in: .whitespacesAndNewlines))
        guard Self.validURL(result.apiUrl), Self.validURL(result.cognitoDomain),
              let auth = URL(string: result.cognitoDomain), auth.path.isEmpty || auth.path == "/",
              !result.clientId.isEmpty, result.clientId.range(of: "^[A-Za-z0-9]+$", options: .regularExpression) != nil
        else { throw ClientError.configuration }
        return result
    }
    private static func validURL(_ value: String) -> Bool {
        guard let url = URL(string: value), let host = url.host, !host.isEmpty,
              url.user == nil, url.password == nil, url.query == nil, url.fragment == nil else { return false }
        return url.scheme == "https"
    }
    public var vaultAccount: String {
        SHA256.hash(data: Data("\(apiUrl)|\(cognitoDomain)|\(clientId)".utf8)).map { String(format: "%02x", $0) }.joined()
    }
    public func apiURL(_ segments: [String], query: [URLQueryItem] = []) throws -> URL {
        guard var components = URLComponents(string: apiUrl) else { throw ClientError.configuration }
        var allowed = CharacterSet.urlPathAllowed
        allowed.remove(charactersIn: "/?#%")
        let suffix = segments.map { $0.addingPercentEncoding(withAllowedCharacters: allowed)! }.joined(separator: "/")
        components.percentEncodedPath = components.percentEncodedPath.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        components.percentEncodedPath = "/" + ([components.percentEncodedPath, suffix].filter { !$0.isEmpty }.joined(separator: "/"))
        components.queryItems = query.isEmpty ? nil : query
        guard let url = components.url else { throw ClientError.configuration }
        return url
    }
}

public enum ClientError: LocalizedError, Equatable {
    case configuration, invalidResponse, signedOut, changedSession, keychain(Int32), authCallback
    case http(Int, String)

    public var status: Int? { if case let .http(status, _) = self { return status }; return nil }
    public var errorDescription: String? {
        switch self {
        case .configuration: return "HomeBuddy’s sign-in configuration is unavailable. Update the app and try again."
        case .invalidResponse: return "The server returned an unexpected response."
        case .signedOut: return "Your session ended. Sign in again."
        case .changedSession: return "The account or household changed. Refresh before continuing."
        case .keychain: return "HomeBuddy couldn’t access its saved sign-in in Keychain. Unlock your Keychain and try again."
        case .authCallback: return "The sign-in response couldn’t be verified. Please try signing in again."
        case let .http(_, message): return message
        }
    }
}
