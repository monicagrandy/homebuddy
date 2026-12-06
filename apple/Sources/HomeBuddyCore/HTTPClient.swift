import Foundation

public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse)
}

private final class NoRedirects: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

public final class URLSessionTransport: HTTPTransport, @unchecked Sendable {
    private let session: URLSession
    public init() {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 120
        session = URLSession(configuration: config, delegate: NoRedirects(), delegateQueue: nil)
    }
    public func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let (data, response) = try await session.data(for: request)
        guard let response = response as? HTTPURLResponse else { throw ClientError.invalidResponse }
        return (data, response)
    }
}

public struct HTTPClient: Sendable {
    public let transport: any HTTPTransport
    public init(transport: any HTTPTransport = URLSessionTransport()) { self.transport = transport }

    public func send(_ url: URL, method: String = "GET", body: Data? = nil, token: String? = nil,
                     contentType: String = "application/json", headers: [String: String] = [:]) async throws -> Data {
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        if body != nil { request.setValue(contentType, forHTTPHeaderField: "Content-Type") }
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        for (key, value) in headers { request.setValue(value, forHTTPHeaderField: key) }
        let (data, response) = try await transport.send(request)
        guard (200..<300).contains(response.statusCode) else {
            let code = response.statusCode
            let detail = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            let message = detail?["detail"] as? String
            let fallback = code == 409 ? "Someone changed this item. Refresh and review before saving again." :
                code == 422 ? "Check the entered values and try again." :
                code == 401 ? "Your session ended. Sign in again." :
                code >= 500 ? "HomeBuddy is temporarily unavailable. Try again shortly." : "The request couldn’t be completed (\(code))."
            throw ClientError.http(code, code >= 500 ? fallback : (message ?? fallback))
        }
        return data
    }
}

public enum Multipart {
    public static let maxPDFBytes = 50 * 1024 * 1024
    public static func pdf(data: Data, name: String, householdId: Int, boundary: String, docType: String = "manual") throws -> Data {
        guard data.count <= maxPDFBytes, data.starts(with: Data("%PDF-".utf8)) else {
            throw ClientError.http(422, "Choose a PDF file up to 50 MB.")
        }
        var result = Data()
        func text(_ value: String) { result.append(Data(value.utf8)) }
        for (key, value) in [("household_id", String(householdId)), ("display_name", String(name.prefix(200))), ("doc_type", docType)] {
            text("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(key)\"\r\n\r\n\(value)\r\n")
        }
        text("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"upload.pdf\"\r\nContent-Type: application/pdf\r\n\r\n")
        result.append(data)
        text("\r\n--\(boundary)--\r\n")
        return result
    }
}
