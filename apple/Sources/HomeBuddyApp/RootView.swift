import SwiftUI
import HomeBuddyCore

struct RootView: View {
    @EnvironmentObject private var store: HomeStore
    @Environment(\.scenePhase) private var scenePhase
    @State private var homeAction: HomeAction?
    enum HomeAction: String, Identifiable { case create, join; var id: String { rawValue } }
    var body: some View {
        Group {
            if store.starting {
                VStack(spacing: 18) { Image(systemName: "house.fill").font(.largeTitle); ProgressView("Opening your home…") }
            } else if store.profile == nil {
                welcome
            } else {
                workspace
            }
        }
        .background(Buddy.paper)
        .preferredColorScheme(.light)
        .sheet(item: $homeAction) { HouseholdEntryView(joining: $0 == .join) }
        .alert("HomeBuddy", isPresented: Binding(get: { store.message != nil }, set: { if !$0 { store.message = nil } })) {
            Button("OK") { store.message = nil }
        } message: { Text(store.message ?? "") }
        .task(id: store.refreshKey) { await store.poll() }
        .onChange(of: scenePhase) { _, value in store.sceneActive = value == .active }
    }
    private var welcome: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) {
                HStack(spacing: 12) {
                    Image(systemName: "house.fill").font(.title2).padding(15).background(Buddy.lime, in: RoundedRectangle(cornerRadius: 16))
                    Text("homebuddy").font(.system(.title, design: .rounded).weight(.heavy))
                }
                Spacer(minLength: 18)
                Text("Your home,\nin good company.").font(.system(size: 48, weight: .heavy, design: .rounded)).minimumScaleFactor(0.7)
                Text("The little jobs. The big plans.\nOne shared place to keep it all together.")
                    .font(.title3).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                VStack(alignment: .leading, spacing: 18) {
                    feature("checklist", "Make room for getting things done", color: Buddy.lime)
                    feature("person.2.fill", "A shared home, with your own sign-in", color: Buddy.sky)
                    feature("doc.text.fill", "Keep household documents close", color: Buddy.aqua)
                }.padding(.vertical, 10)
                if store.cleanupRequired {
                    InlineError(text: "Your previous sign-in still needs to be removed from Keychain.")
                    Button("Retry sign-out") { Task { await store.signOut() } }.buttonStyle(.borderedProminent).foregroundStyle(.white)
                } else {
                    Button(store.pendingDeletionSubject != nil ? "Sign in to finish account deletion" : "Sign in") {
                        Task { await store.signIn() }
                    }.buttonStyle(.borderedProminent).foregroundStyle(.white).controlSize(.large).disabled(store.busy)
                    if store.canRetryRestore {
                        Button("Retry saved sign-in") { Task { await store.restore() } }.disabled(store.busy)
                    }
                }
                if store.busy { ProgressView("Connecting…") }
                Text("Your household stays in sync while you’re online.").font(.caption).foregroundStyle(.secondary)
            }.padding(36).frame(maxWidth: 600, alignment: .leading).frame(maxWidth: .infinity)
        }.foregroundStyle(Buddy.ink)
    }
    private func feature(_ icon: String, _ title: String, color: Color) -> some View {
        HStack(spacing: 14) {
            Image(systemName: icon).frame(width: 36, height: 36).background(color, in: RoundedRectangle(cornerRadius: 10))
            Text(title).font(.callout.weight(.medium))
        }
    }
    private var workspace: some View {
        NavigationSplitView {
            VStack(alignment: .leading, spacing: 0) {
                HStack {
                    Image(systemName: "house.fill").padding(10).background(Buddy.lime, in: RoundedRectangle(cornerRadius: 11))
                    Text("homebuddy").font(.system(.title2, design: .rounded).weight(.heavy))
                }.padding(20)
                if !store.households.isEmpty {
                    Picker("Household", selection: $store.householdId) {
                        ForEach(store.households) { Text($0.name).tag(Optional($0.id)) }
                    }.padding(.horizontal, 16).padding(.bottom, 12).disabled(store.busy)
                }
                List(selection: $store.section) {
                    ForEach(HomeStore.Section.allCases.filter { !store.deletionPending || $0 == .account }) { section in
                        NavigationLink(value: section) { Label(section.rawValue, systemImage: section.symbol).padding(.vertical, 5) }
                    }
                    if !store.deletionPending {
                        SwiftUI.Section("Your homes") {
                            Button("Create a household", systemImage: "plus") { homeAction = .create }
                            Button("Join with invitation", systemImage: "envelope") { homeAction = .join }
                        }.disabled(store.busy)
                    }
                }.listStyle(.sidebar)
                VStack(alignment: .leading, spacing: 5) {
                    Text(store.profile?.displayName ?? store.profile?.email ?? "").font(.caption.weight(.semibold))
                    Label(store.isPreview ? "Preview · sample data" : store.syncIssue != nil ? "Connection interrupted · refresh to retry" : store.refreshing ? "Refreshing…" : "Online workspace", systemImage: store.syncIssue != nil ? "wifi.exclamationmark" : store.refreshing ? "arrow.clockwise" : "network")
                        .font(.caption2).foregroundStyle(.secondary)
                }.padding(20)
            }.foregroundStyle(Buddy.ink).background(Buddy.paper)
            .navigationSplitViewColumnWidth(min: 220, ideal: 260, max: 310)
        } detail: {
            NavigationStack {
                if store.section == .account || store.deletionPending { AccountView() }
                else if let household = store.household {
                    Group {
                        switch store.section ?? .lists {
                        case .lists: ListsView()
                        case .documents: DocumentsView()
                        case .household: MembersView()
                        case .account: AccountView()
                        }
                    }.id(household.id)
                } else {
                    VStack {
                        BuddyEmpty(icon: "house", title: "Let’s make this your home", subtitle: "Create a household or use an invitation to join one.")
                        Button("Create a household") { homeAction = .create }.buttonStyle(.borderedProminent)
                        Button("Join with invitation") { homeAction = .join }.padding(.top, 10)
                    }.navigationTitle("Welcome home")
                }
            }.background(Buddy.paper)
        }
    }
}

struct HouseholdEntryView: View {
    let joining: Bool
    @EnvironmentObject private var store: HomeStore
    @Environment(\.dismiss) private var dismiss
    @State private var value = ""
    @State private var error: String?
    var body: some View {
        NavigationStack {
            Form {
                TextField(joining ? "Invitation token" : "Household name", text: $value).verbatimInput(joining)
                if joining { Text("Paste the token shared by the household owner. Sign in with the verified email they invited.").font(.callout).foregroundStyle(.secondary) }
                if let error { InlineError(text: error) }
            }.formStyle(.grouped).navigationTitle(joining ? "Join a household" : "A place to call home")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button(joining ? "Join" : "Create") { Task {
                            do {
                                if joining { try await store.join(token: value) } else { try await store.createHousehold(name: value) }
                                dismiss()
                            } catch { self.error = error.localizedDescription }
                        } }.disabled(store.busy || value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || (!joining && value.count > 50))
                    }
                }
        }.frame(minWidth: 340, minHeight: 280)
    }
}
