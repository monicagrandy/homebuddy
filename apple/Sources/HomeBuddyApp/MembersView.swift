import SwiftUI
import HomeBuddyCore
#if os(macOS)
import AppKit
#else
import UIKit
#endif

struct MembersView: View {
    @EnvironmentObject private var store: HomeStore
    @State private var inviting = false
    @State private var removing: Member?
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                BuddyHeading(eyebrow: "Better together", title: store.household?.name ?? "Your household", subtitle: "Your own sign-ins. One shared home.")
                NavigationLink {
                    AgentConnectionsView()
                } label: {
                    Label("Agent connections", systemImage: "key.horizontal")
                        .frame(maxWidth: .infinity, alignment: .leading).padding(18)
                        .background(.white, in: RoundedRectangle(cornerRadius: 18))
                }.buttonStyle(.plain)
                VStack(spacing: 0) {
                    ForEach(store.members) { member in
                        HStack(spacing: 14) {
                            Text(String(member.name.prefix(1)).uppercased()).font(.headline).frame(width: 42, height: 42).background(Buddy.sky, in: Circle())
                            VStack(alignment: .leading, spacing: 4) {
                                Text(member.name).fontWeight(.semibold)
                                Text(member.role.capitalized + (member.id == store.profile?.id ? " · You" : "")).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if store.household?.isOwner == true {
                                Menu {
                                    Button(member.role == "owner" ? "Make member" : "Make owner") {
                                        Task { do { try await store.changeMember(member, role: member.role == "owner" ? "member" : "owner") } catch { store.report(error) } }
                                    }
                                    Button("Remove from household", role: .destructive) { removing = member }
                                } label: { Image(systemName: "ellipsis").padding(8) }.menuStyle(.automatic).fixedSize().disabled(store.busy)
                            } else if member.id == store.profile?.id {
                                Button("Leave") { removing = member }.disabled(store.busy)
                            }
                        }.padding(18)
                        if member.id != store.members.last?.id { Divider() }
                    }
                }.background(.white, in: RoundedRectangle(cornerRadius: 18))
                if store.household?.isOwner == true {
                    HStack {
                        Text("Invitations").font(.system(.title2, design: .rounded).weight(.bold))
                        Spacer()
                        Button("Invite someone", systemImage: "plus") { inviting = true }.buttonStyle(.borderedProminent).disabled(store.busy)
                    }
                    if store.invitations.isEmpty { Text("Make room for the people who share your home.").foregroundStyle(.secondary) }
                    ForEach(store.invitations) { invitation in
                        HStack {
                            VStack(alignment: .leading, spacing: 5) {
                                Text(invitation.email)
                                Text(invitationLabel(invitation)).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if invitation.status == "pending" {
                                Button("Revoke", role: .destructive) { Task { do { try await store.revoke(invitation) } catch { store.report(error) } } }.disabled(store.busy)
                            }
                        }.padding(16).background(.white, in: RoundedRectangle(cornerRadius: 12))
                    }
                }
            }.padding(28)
        }.background(Buddy.paper).navigationTitle("Household")
            .toolbar { ToolbarItem { Button("Refresh", systemImage: "arrow.clockwise") { Task { await store.refresh() } }.disabled(store.refreshing || store.busy) } }
            .refreshable { await store.refresh() }
            .sheet(isPresented: $inviting) { InvitationEditor() }
            .confirmationDialog("Remove \(removing?.name ?? "member") from this household?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible) {
                Button("Remove member", role: .destructive) {
                    if let member = removing { Task { do { try await store.changeMember(member) } catch { store.report(error) } } }
                }
            } message: { Text("They’ll lose access to shared lists and documents. Their assigned todos will become unassigned.") }
    }
    private func invitationLabel(_ invitation: Invitation) -> String {
        guard invitation.status == "pending", let expiry = invitation.expiresAt else { return invitation.status.capitalized }
        let format = ISO8601DateFormatter()
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let date = format.date(from: expiry) ?? ISO8601DateFormatter().date(from: expiry)
        if let date, date < Date() { return "Expired" }
        return "Pending · expires \(expiry.prefix(10))"
    }
}

struct InvitationEditor: View {
    @EnvironmentObject private var store: HomeStore
    @Environment(\.dismiss) private var dismiss
    @State private var email = ""
    @State private var invitation: Invitation?
    @State private var error: String?
    var body: some View {
        NavigationStack {
            Form {
                if let token = invitation?.token {
                    Text("You’re ready to share.").font(.title2.bold())
                    Text("Send this invitation token to \(invitation?.email ?? email). They’ll sign in with that verified email and choose Join with invitation.")
                    Text(token).font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                    ShareLink(item: token) { Label("Share invitation", systemImage: "square.and.arrow.up") }
                    Text("This token expires in seven days and is shown only here. If you close this window before sharing it, create a new invitation.").font(.caption).foregroundStyle(.secondary)
                } else {
                    TextField("Their email address", text: $email).verbatimInput()
                    Text("Each person uses their own sign-in. Invitations grant access to your shared household lists and documents.").font(.callout).foregroundStyle(.secondary)
                }
                if let error { InlineError(text: error) }
            }.formStyle(.grouped).navigationTitle("Invite someone home")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button(invitation == nil ? "Cancel" : "Done") { dismiss() } }
                    if invitation == nil {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Create invitation") { Task { do { invitation = try await store.invite(email: email) } catch { self.error = error.localizedDescription } } }
                                .disabled(store.busy || !email.contains("@"))
                        }
                    }
                }
        }.frame(minWidth: 340, minHeight: 350)
    }
}

struct AccountView: View {
    @EnvironmentObject private var store: HomeStore
    @State private var deleting = false
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                BuddyHeading(eyebrow: "Your corner", title: "Hello, \(store.profile?.displayName ?? "neighbor").", subtitle: store.profile?.email ?? "")
                if store.deletionPending {
                    InlineError(text: "Account deletion hasn’t been confirmed. Some data may already have been removed. Retry to finish closing the original account.")
                    Button("Retry account deletion", role: .destructive) { Task { await store.deleteAccount() } }.disabled(store.busy)
                    Button("Sign out and finish later") { Task { await store.signOut() } }.disabled(store.busy)
                } else {
                    Label("Your household data is shared only with its members.", systemImage: "person.2.badge.key")
                    Label("Edits sync while you’re connected to HomeBuddy.", systemImage: "network")
                    Divider()
                    Button("Sign out of this device") { Task { await store.signOut() } }.buttonStyle(.bordered).disabled(store.busy)
                    VStack(alignment: .leading, spacing: 12) {
                        Text("Delete your account").font(.headline)
                        Text("Shared household work stays for other members. If you’re the only member, the household and its documents are deleted too.").font(.callout).foregroundStyle(.secondary)
                        Button("Delete account…", role: .destructive) { deleting = true }.disabled(store.busy)
                    }.padding(.top, 20)
                }
            }.padding(28).frame(maxWidth: 680, alignment: .leading).frame(maxWidth: .infinity, alignment: .leading)
        }.background(Buddy.paper).navigationTitle("Account")
            .alert("Delete your HomeBuddy account?", isPresented: $deleting) {
                Button("Cancel", role: .cancel) {}
                Button("Delete account", role: .destructive) { Task { await store.deleteAccount() } }
            } message: { Text("This permanently removes your account and any household only you belong to. Shared households remain available to their other members.") }
    }
}

struct AgentConnectionsView: View {
    @EnvironmentObject private var store: HomeStore
    @State private var connections: [AgentConnection] = []
    @State private var creating = false
    @State private var revoking: AgentConnection?
    @State private var viewing: AgentConnection?
    @State private var error: String?
    @State private var loading = false
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                BuddyHeading(eyebrow: "A little help at home", title: "Your agents, your say.",
                             subtitle: "Choose what Muse or another personal agent can do in this household.")
                Button("Connect an agent", systemImage: "plus") { creating = true }
                    .buttonStyle(.borderedProminent).disabled(store.busy || store.isPreview)
                Text("Each connection acts with its creator’s household access. You can revoke your connections; household owners can revoke any connection here.")
                    .font(.callout).foregroundStyle(.secondary)
                if loading { ProgressView() }
                if let error { InlineError(text: error) }
                if connections.isEmpty && !loading { Text("No agents connected yet.").foregroundStyle(.secondary) }
                ForEach(connections) { agent in
                    VStack(alignment: .leading, spacing: 12) {
                        HStack {
                            Text(agent.name).font(.headline)
                            Spacer()
                            Text(agent.revokedAt != nil ? "Revoked" : agent.isActive ? "Active" : "Expired").font(.caption)
                        }
                        Text(agent.scopes.map(scopeName).joined(separator: " · ")).font(.callout)
                        Text("Expires \(agent.expiresAt.prefix(10))" + (agent.userId == store.profile?.id ? " · Created by you" : " · Household connection"))
                            .font(.caption).foregroundStyle(.secondary)
                        if let used = agent.lastUsedAt { Text("Last used \(used.prefix(19)) UTC").font(.caption).foregroundStyle(.secondary) }
                        HStack {
                            Button("Recent activity") { viewing = agent }
                            Spacer()
                            if agent.isActive {
                                Button("Revoke", role: .destructive) { revoking = agent }.disabled(store.busy)
                            }
                        }
                    }.padding(18).background(.white, in: RoundedRectangle(cornerRadius: 16))
                }
            }.padding(28).frame(maxWidth: 720, alignment: .leading).frame(maxWidth: .infinity)
        }.background(Buddy.paper).navigationTitle("Agent connections")
            .task(id: store.householdId) { connections = []; error = nil; creating = false; viewing = nil; revoking = nil; await reload() }
            .refreshable { await reload() }
            .toolbar { ToolbarItem { Button("Refresh", systemImage: "arrow.clockwise") { Task { await reload() } }.disabled(loading) } }
            .sheet(isPresented: $creating, onDismiss: { Task { await reload() } }) {
                AgentConnectionEditor().id(store.householdId)
            }
            .sheet(item: $viewing) { AgentActivityView(agent: $0) }
            .confirmationDialog("Revoke \(revoking?.name ?? "agent")?", isPresented: Binding(get: { revoking != nil }, set: { if !$0 { revoking = nil } }), titleVisibility: .visible) {
                Button("Revoke connection", role: .destructive) {
                    if let agent = revoking { Task { do { try await store.revokeAgent(agent); await reload() } catch { self.error = error.localizedDescription } } }
                }
            } message: { Text("This token will stop working. Your household’s lists and documents will stay in place.") }
    }
    private func reload() async {
        guard !store.isPreview else { return }
        loading = true
        defer { loading = false }
        do { connections = try await store.agentConnections(); error = nil }
        catch { self.error = error.localizedDescription }
    }
    private func scopeName(_ scope: String) -> String {
        switch scope { case "lists:read": "Read lists"; case "lists:write": "Edit lists"; case "documents:read": "Read redacted document excerpts"; default: scope }
    }
}

struct AgentConnectionEditor: View {
    @EnvironmentObject private var store: HomeStore
    @Environment(\.dismiss) private var dismiss
    @State private var name = "Muse"
    @State private var readLists = true
    @State private var editLists = false
    @State private var readDocuments = false
    @State private var days = 30
    @State private var created: AgentConnection?
    @State private var error: String?
    @State private var copied = false
    var body: some View {
        NavigationStack {
            Form {
                if let created, let token = created.token {
                    Section("Connection ready") {
                        Text("This token is shown only once. Add it through Muse’s secure credentials prompt, not in a chat message. It is limited to this household and the permissions you selected.")
                        Text(token).font(.system(.caption, design: .monospaced)).textSelection(.enabled).privacySensitive()
                        Button(copied ? "Copied" : "Copy connection token") {
                            #if os(macOS)
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(token, forType: .string)
                            #else
                            UIPasteboard.general.setItems([[UIPasteboard.typeAutomatic: token]],
                                options: [.localOnly: true, .expirationDate: Date().addingTimeInterval(120)])
                            #endif
                            copied = true
                        }
                        Text("Expires \(created.expiresAt.prefix(10)). Revoke it here if it is lost or shared by mistake.").font(.caption)
                    }
                    Section("Connect privately") {
                        Text("Ask Muse to create a private HomeBuddy connector using this tool schema:")
                        Text(store.configuration.apiUrl + "/agent/openapi.json").textSelection(.enabled)
                        Text("Use an Authorization: Bearer credential. For clients that accept a supplied MCP bearer token, the MCP endpoint is:")
                        Text(store.configuration.apiUrl + "/mcp").textSelection(.enabled)
                        Text("No public directory submission is needed. If Muse requests OAuth instead of a supplied credential, this version’s private connection method is not compatible with that flow.").font(.caption).foregroundStyle(.secondary)
                    }
                } else {
                    Section("Your household") {
                        Text(store.household?.name ?? "Current household").font(.headline)
                        TextField("Agent name", text: $name)
                        Toggle("Read lists and todos", isOn: $readLists)
                            .onChange(of: readLists) { _, value in if !value { editLists = false } }
                        Toggle("Create, edit, and delete lists and todos", isOn: $editLists)
                            .onChange(of: editLists) { _, value in if value { readLists = true } }
                        Toggle("Read redacted document excerpts", isOn: $readDocuments)
                        Text("Document access includes verified indexed excerpts. It does not include original PDFs. Redaction follows the household document policy and may not remove all personal information.").font(.caption).foregroundStyle(.secondary)
                        Picker("Expires after", selection: $days) {
                            Text("7 days").tag(7); Text("30 days").tag(30); Text("90 days").tag(90)
                        }
                    }
                    Text("The agent acts as you within this household. Removing you from the household also revokes this connection.").font(.callout)
                }
                if let error { InlineError(text: error) }
            }.formStyle(.grouped).navigationTitle(created == nil ? "Connect an agent" : "Save your connection")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button(created == nil ? "Cancel" : "Done") { dismiss() }.disabled(store.busy) }
                    if created == nil {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Create connection") { Task { await create() } }
                                .disabled(store.busy || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || (!readLists && !readDocuments))
                        }
                    }
                }
        }.frame(minWidth: 340, minHeight: 450)
            .interactiveDismissDisabled(store.busy)
            .onDisappear { created = nil }
    }
    private func create() async {
        var scopes: [String] = []
        if readLists { scopes.append("lists:read") }
        if editLists { scopes.append("lists:write") }
        if readDocuments { scopes.append("documents:read") }
        do { created = try await store.connectAgent(name: name, scopes: scopes, days: days); error = nil }
        catch { self.error = error.localizedDescription }
    }
}

struct AgentActivityView: View {
    let agent: AgentConnection
    @EnvironmentObject private var store: HomeStore
    @Environment(\.dismiss) private var dismiss
    @State private var activities: [AgentActivity] = []
    @State private var error: String?
    var body: some View {
        NavigationStack {
            List {
                Text("Activity records the action and result, without storing token values, document excerpts, or todo contents in the activity log.").font(.callout)
                if let error { InlineError(text: error) }
                ForEach(activities) { item in
                    VStack(alignment: .leading, spacing: 5) {
                        Text(item.tool.replacingOccurrences(of: "_", with: " ").capitalized)
                        Text("\(item.createdAt.prefix(19)) UTC · \(item.status == 200 ? "Completed" : "HTTP \(item.status)")")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }.navigationTitle(agent.name + " activity")
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
                .task { do { activities = try await store.agentActivity(agent) } catch { self.error = error.localizedDescription } }
        }.frame(minWidth: 340, minHeight: 350)
    }
}
