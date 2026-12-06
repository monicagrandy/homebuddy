import SwiftUI
import HomeBuddyCore

struct ListsView: View {
    @EnvironmentObject private var store: HomeStore
    @State private var creating = false
    @State private var renaming: SharedList?
    @State private var deleting: SharedList?
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) {
                BuddyHeading(eyebrow: store.household?.name ?? "Your home", title: "A home for every list.", subtitle: "Small errands, weekend plans, and everything in between.")
                if store.lists.isEmpty {
                    BuddyEmpty(icon: "checklist", title: "Start with one little list", subtitle: "Shopping, repairs, or that project you’ve been meaning to start.")
                    Button("Create your first list", systemImage: "plus") { creating = true }.buttonStyle(.borderedProminent)
                } else {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 230), spacing: 18)], spacing: 18) {
                        ForEach(Array(store.lists.enumerated()), id: \.element.id) { index, list in
                            NavigationLink { TodosView(list: list) } label: { card(list, index: index) }.buttonStyle(.plain)
                                .contextMenu {
                                    Button("Rename", systemImage: "pencil") { renaming = list }
                                    Button("Delete list", systemImage: "trash", role: .destructive) { deleting = list }
                                }
                        }
                    }
                }
            }.padding(28)
        }.background(Buddy.paper).navigationTitle("Lists")
            .toolbar {
                ToolbarItem { Button("Refresh", systemImage: "arrow.clockwise") { Task { await store.refresh() } }.disabled(store.refreshing || store.busy) }
                ToolbarItem { Button("New list", systemImage: "plus") { creating = true }.disabled(store.busy) }
            }
            .refreshable { await store.refresh() }
            .sheet(isPresented: $creating) { ListEditor(list: nil) }
            .sheet(item: $renaming) { ListEditor(list: $0) }
            .confirmationDialog("Delete \(deleting?.name ?? "list") and all its todos?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                Button("Delete list", role: .destructive) {
                    if let list = deleting { Task { do { try await store.deleteList(list) } catch { await store.refresh(); store.report(error) } } }
                }
            }
    }
    private func card(_ list: SharedList, index: Int) -> some View {
        VStack(alignment: .leading, spacing: 26) {
            HStack { Image(systemName: index % 3 == 0 ? "checklist" : index % 3 == 1 ? "basket" : "hammer").font(.title2); Spacer(); Image(systemName: "arrow.up.right").font(.callout) }
            Text(list.name).font(.system(.title2, design: .rounded).weight(.bold)).lineLimit(3)
            Text("Shared with your household").font(.caption)
        }.foregroundStyle(Buddy.ink).padding(22).frame(maxWidth: .infinity, minHeight: 180, alignment: .leading)
            .background([Buddy.sky, Buddy.lime.opacity(0.75), Buddy.aqua.opacity(0.35)][index % 3], in: RoundedRectangle(cornerRadius: 20))
            .overlay(RoundedRectangle(cornerRadius: 20).stroke(Buddy.ink.opacity(0.12), lineWidth: 1))
    }
}

struct ListEditor: View {
    let list: SharedList?
    @EnvironmentObject private var store: HomeStore
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var version: Int?
    @State private var error: String?
    @State private var conflict: SharedList?
    var body: some View {
        NavigationStack {
            Form {
                TextField("List name", text: $name)
                if let error { InlineError(text: error) }
                if let conflict {
                    Text("Current name: \(conflict.name)")
                    Button("Keep my name and use current version") { version = conflict.version; self.conflict = nil; error = nil }
                    Button("Use current name") { name = conflict.name; version = conflict.version; self.conflict = nil; error = nil }
                }
            }.formStyle(.grouped).navigationTitle(list == nil ? "A fresh list" : "Rename list")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save") { Task { await save() } }
                            .disabled(store.busy || conflict != nil || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || name.count > 120)
                    }
                }
        }.frame(minWidth: 340, minHeight: 250).onAppear { name = list?.name ?? ""; version = list?.version }
    }
    private func save() async {
        do {
            if let list { try await store.rename(list, name: name, version: version ?? list.version) }
            else { try await store.createList(name: name) }
            dismiss()
        } catch {
            if (error as? ClientError)?.status == 409 {
                await store.refresh()
                conflict = store.lists.first { $0.id == list?.id }
            }
            self.error = error.localizedDescription
        }
    }
}

struct TodosView: View {
    let list: SharedList
    @EnvironmentObject private var store: HomeStore
    @State private var creating = false
    @State private var editing: Todo?
    @State private var deleting: Todo?
    @State private var showCompleted = true
    private var visible: [Todo] { store.todos.filter { showCompleted || !$0.completed }.sorted { a, b in a.completed == b.completed ? a.id < b.id : !a.completed } }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 16) {
                BuddyHeading(eyebrow: "A little progress", title: store.lists.first { $0.id == list.id }?.name ?? list.name,
                             subtitle: "\(store.todos.filter(\.completed).count) of \(store.todos.count) done. Every little bit counts.")
                Toggle("Show completed", isOn: $showCompleted).toggleStyle(.switch).font(.callout).frame(maxWidth: 240)
            }.padding(24)
            if store.activeListId != list.id || !store.lists.contains(where: { $0.id == list.id }) {
                BuddyEmpty(icon: "rectangle.slash", title: "This list is no longer available", subtitle: "It may have been removed. Go back to see your current lists.")
            } else if visible.isEmpty {
                BuddyEmpty(icon: "checkmark.circle", title: store.todos.isEmpty ? "What’s first on the list?" : "All clear for now", subtitle: "Add a todo and share the work with your household.")
            } else {
                List(visible) { todo in row(todo) }.listStyle(.inset).scrollContentBackground(.hidden)
            }
            Spacer(minLength: 0)
        }.background(Buddy.paper).navigationTitle(list.name)
            .toolbar {
                ToolbarItem { Button("Refresh", systemImage: "arrow.clockwise") { Task { await store.refresh() } }.disabled(store.refreshing || store.busy) }
                ToolbarItem { Button("Add todo", systemImage: "plus") { creating = true }.disabled(store.busy || store.activeListId != list.id) }
            }
            .refreshable { await store.refresh() }
            .task(id: list.id) { await store.openList(list) }
            .onDisappear { if store.activeListId == list.id { store.activeListId = nil } }
            .sheet(isPresented: $creating) { TodoEditor(list: list, item: nil) }
            .sheet(item: $editing) { TodoEditor(list: list, item: $0) }
            .confirmationDialog("Delete this todo?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                Button("Delete todo", role: .destructive) {
                    if let item = deleting { Task { do { try await store.deleteTodo(item) } catch { await store.refresh(); store.report(error) } } }
                }
            }
    }
    private func row(_ item: Todo) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Button {
                Task { do { try await store.toggle(item) } catch { await store.refresh(); store.report(error) } }
            } label: {
                Image(systemName: item.completed ? "checkmark.circle.fill" : "circle").font(.title2)
                    .foregroundStyle(item.completed ? Buddy.aqua : Buddy.ink.opacity(0.55))
                    .frame(minWidth: 36, minHeight: 40)
            }.buttonStyle(.plain).disabled(store.busy).accessibilityLabel(item.completed ? "Reopen \(item.title)" : "Complete \(item.title)")
            Button { editing = item } label: {
                VStack(alignment: .leading, spacing: 7) {
                    Text(item.title).font(.body.weight(.medium)).strikethrough(item.completed).foregroundStyle(item.completed ? Color.secondary : Buddy.ink)
                    if let notes = item.notes, !notes.isEmpty { Text(notes).font(.callout).foregroundStyle(.secondary).lineLimit(2) }
                    HStack(spacing: 14) {
                        if let due = item.dueDate { Label(due, systemImage: "calendar") }
                        if let assignee = store.members.first(where: { $0.id == item.assigneeUserId }) { Label(assignee.name, systemImage: "person") }
                    }.font(.caption).foregroundStyle(.secondary)
                }.frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 8).contentShape(Rectangle())
            }.buttonStyle(.plain).disabled(store.busy)
            Menu {
                Button("Edit", systemImage: "pencil") { editing = item }
                Button("Delete", systemImage: "trash", role: .destructive) { deleting = item }
            } label: { Image(systemName: "ellipsis").frame(width: 30, height: 40) }.menuStyle(.automatic).fixedSize()
        }.listRowBackground(Color.white.opacity(0.8))
    }
}

struct TodoEditor: View {
    let list: SharedList
    let item: Todo?
    @EnvironmentObject private var store: HomeStore
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var notes = ""
    @State private var hasDue = false
    @State private var due = Date()
    @State private var assignee: Int?
    @State private var version: Int?
    @State private var error: String?
    @State private var conflict: Todo?
    var body: some View {
        NavigationStack {
            Form {
                SwiftUI.Section("The task") {
                    TextField("What needs doing?", text: $title, axis: .vertical).lineLimit(1...4)
                    TextField("Notes (optional)", text: $notes, axis: .vertical).lineLimit(3...8)
                }
                SwiftUI.Section("Make a plan") {
                    Picker("Assigned to", selection: $assignee) {
                        Text("Anyone").tag(nil as Int?)
                        ForEach(store.members) { Text($0.name).tag(Optional($0.id)) }
                    }
                    Toggle("Due date", isOn: $hasDue)
                    if hasDue { DatePicker("Due", selection: $due, displayedComponents: .date) }
                }
                if let error { InlineError(text: error) }
                if let conflict {
                    SwiftUI.Section("Someone updated this todo") {
                        Text(conflict.title).fontWeight(.semibold)
                        if let notes = conflict.notes { Text(notes) }
                        Text("Due: \(conflict.dueDate ?? "None") · \(conflict.completed ? "Completed" : "Open")").font(.caption)
                        Button("Keep my edits and use current version") { version = conflict.version; self.conflict = nil; error = nil }
                        Button("Load their latest changes") { load(conflict); self.conflict = nil; error = nil }
                    }
                }
                if let item, let updater = store.members.first(where: { $0.id == item.updatedByUserId }) {
                    Text("Last changed by \(updater.name)").font(.caption).foregroundStyle(.secondary)
                }
            }.formStyle(.grouped).navigationTitle(item == nil ? "One little thing" : "Edit todo")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save") { Task { await save() } }
                            .disabled(store.busy || conflict != nil || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || title.count > 500 || notes.count > 10000)
                    }
                }
        }.frame(minWidth: 340, minHeight: 470).onAppear { if let item { load(item) } }
    }
    private func load(_ item: Todo) {
        title = item.title; notes = item.notes ?? ""; assignee = item.assigneeUserId
        hasDue = item.dueDate != nil; due = item.dueDate.flatMap(CalendarDate.date) ?? Date(); version = item.version
    }
    private func save() async {
        do {
            try await store.saveTodo(list: list, item: item, title: title, notes: notes, dueDate: hasDue ? CalendarDate.string(due) : nil, assignee: assignee, version: version)
            dismiss()
        } catch {
            if (error as? ClientError)?.status == 409 { await store.refresh(); conflict = store.todos.first { $0.id == item?.id } }
            self.error = error.localizedDescription
        }
    }
}
