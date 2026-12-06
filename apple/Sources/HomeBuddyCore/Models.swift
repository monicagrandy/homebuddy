import Foundation

public struct Profile: Codable, Equatable, Sendable {
    public let id: Int
    public let email: String
    public let displayName: String?
    public let cognitoSub: String?
    public static func closingAccount(subject: String) -> Self {
        Self(id: -1, email: "", displayName: "Account closure", cognitoSub: subject)
    }
}

public struct Household: Codable, Identifiable, Equatable, Sendable {
    public let id: Int
    public let name: String
    public let role: String
    public var isOwner: Bool { role == "owner" }
}

public struct Member: Codable, Identifiable, Equatable, Sendable {
    public let userId: Int
    public let displayName: String?
    public let email: String
    public let role: String
    public var id: Int { userId }
    public var name: String { displayName?.isEmpty == false ? displayName! : email }
}

public struct SharedList: Codable, Identifiable, Equatable, Sendable {
    public let id: Int
    public let householdId: Int
    public let name: String
    public let version: Int
}

public struct Todo: Codable, Identifiable, Equatable, Sendable {
    public let id: Int
    public let householdId: Int
    public let listId: Int
    public let title: String
    public let notes: String?
    public let dueDate: String?
    public let assigneeUserId: Int?
    public let completed: Bool
    public let completedAt: String?
    public let version: Int
    public let createdByUserId: Int?
    public let updatedByUserId: Int?
    public let updatedAt: String
}

public struct Invitation: Codable, Identifiable, Equatable, Sendable {
    public let id: Int
    public let email: String
    public let status: String
    public let expiresAt: String?
    public let token: String?
}

public struct HouseholdDocument: Codable, Identifiable, Equatable, Sendable {
    public let id: Int
    public let entryId: String
    public let displayName: String
    public let docType: String
    public let status: String
    public let downloadUrl: String?
}

public struct DocumentJob: Codable, Sendable {
    public let jobId: String?
    public let entryId: String
    public let status: String
    public let error: String?
    public var finished: Bool { ["succeeded", "failed", "duplicate"].contains(status) }
}

public struct AgentConnection: Codable, Identifiable, Sendable {
    public let id: String
    public let householdId: Int
    public let userId: Int
    public let name: String
    public let scopes: [String]
    public let createdAt: String
    public let expiresAt: String
    public let revokedAt: String?
    public let lastUsedAt: String?
    public let token: String?
    public var isActive: Bool {
        guard revokedAt == nil else { return false }
        let format = ISO8601DateFormatter()
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        guard let date = format.date(from: expiresAt) ?? ISO8601DateFormatter().date(from: expiresAt) else { return false }
        return date > Date()
    }
}

public struct AgentActivity: Codable, Identifiable, Sendable {
    public let id: Int
    public let tool: String
    public let status: Int
    public let createdAt: String
}

public enum APIJSON {
    public static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }
    public static func body(_ values: [String: Any]) throws -> Data {
        try JSONSerialization.data(withJSONObject: values, options: [.sortedKeys])
    }
}

public enum CalendarDate {
    public static func string(_ date: Date, timeZone: TimeZone = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = timeZone
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: date)
    }
    public static func date(_ string: String) -> Date? {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.dateFormat = "yyyy-MM-dd"
        formatter.isLenient = false
        guard let date = formatter.date(from: string), Self.string(date) == string else { return nil }
        return date
    }
}
