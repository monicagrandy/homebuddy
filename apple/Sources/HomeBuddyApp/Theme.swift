import SwiftUI

// HomeBuddy's existing ink, sky, lime and aqua palette.
enum Buddy {
    static let ink = Color(red: 23/255, green: 21/255, blue: 59/255)
    static let sky = Color(red: 187/255, green: 221/255, blue: 255/255)
    static let lime = Color(red: 204/255, green: 1, blue: 0)
    static let aqua = Color(red: 0, green: 204/255, blue: 170/255)
    static let paper = Color(red: 0.98, green: 0.97, blue: 0.94)
}

struct BuddyHeading: View {
    let eyebrow: String
    let title: String
    let subtitle: String
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(eyebrow.uppercased()).font(.system(.caption, design: .monospaced).weight(.bold)).tracking(2)
            Text(title).font(.system(.largeTitle, design: .rounded).weight(.heavy))
            Text(subtitle).foregroundStyle(.secondary)
        }.foregroundStyle(Buddy.ink).frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct BuddyEmpty: View {
    let icon: String
    let title: String
    let subtitle: String
    var body: some View {
        VStack(spacing: 16) {
            Image(systemName: icon).font(.system(size: 36, weight: .medium)).frame(width: 80, height: 80)
                .background(Buddy.sky, in: RoundedRectangle(cornerRadius: 22))
            Text(title).font(.system(.title2, design: .rounded).weight(.bold))
            Text(subtitle).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: 360)
        }.foregroundStyle(Buddy.ink).padding(36).frame(maxWidth: .infinity)
    }
}

struct InlineError: View {
    let text: String
    var body: some View {
        Label(text, systemImage: "exclamationmark.circle.fill").font(.callout)
            .foregroundStyle(.red).fixedSize(horizontal: false, vertical: true).accessibilityAddTraits(.isStaticText)
    }
}

extension View {
    @ViewBuilder func verbatimInput(_ enabled: Bool = true) -> some View {
        if enabled {
            #if os(iOS)
            self.textInputAutocapitalization(.never).autocorrectionDisabled()
            #else
            self.autocorrectionDisabled()
            #endif
        } else { self }
    }
}
