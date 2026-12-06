import SwiftUI
import HomeBuddyCore

struct MembersView: View {
    @EnvironmentObject private var store: HomeStore
    @State private var inviting = false
    @State private var removing: Member?
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                BuddyHeading(eyebrow: "Better together", title: store.household?.name ?? "Your household", subtitle: "Your own sign-ins. One shared home.")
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
