import AuthenticationServices
import HomeBuddyCore
#if os(macOS)
import AppKit
#else
import UIKit
#endif

@MainActor
final class BrowserSignIn: NSObject, ASWebAuthenticationPresentationContextProviding {
    private var session: ASWebAuthenticationSession?
    private var continuation: CheckedContinuation<URL, Error>?
    func signIn(configuration: AppConfiguration) async throws -> (String, String) {
        let pkce = try PKCE()
        let url = try pkce.authorizeURL(configuration)
        defer { session = nil; continuation = nil }
        let callback: URL = try await withCheckedThrowingContinuation { continuation in
            self.continuation = continuation
            session = ASWebAuthenticationSession(url: url, callbackURLScheme: AppConfiguration.callback.scheme) { [weak self] url, error in
                Task { @MainActor in self?.finish(url: url, error: error) }
            }
            session?.presentationContextProvider = self
            session?.prefersEphemeralWebBrowserSession = true
            if session?.start() != true { finish(url: nil, error: ClientError.authCallback) }
        }
        return (try pkce.code(from: callback), pkce.verifier)
    }
    private func finish(url: URL?, error: Error?) {
        guard let continuation else { return }
        self.continuation = nil
        if let url { continuation.resume(returning: url) }
        else { continuation.resume(throwing: error ?? ClientError.authCallback) }
    }
    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        #if os(macOS)
        return NSApplication.shared.keyWindow ?? NSApplication.shared.windows.first ?? NSWindow()
        #else
        return UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            .flatMap(\.windows).first(where: \.isKeyWindow) ?? UIWindow()
        #endif
    }
}
