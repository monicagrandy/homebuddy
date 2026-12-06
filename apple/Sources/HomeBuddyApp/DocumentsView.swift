import SwiftUI
import UniformTypeIdentifiers
import PDFKit
import HomeBuddyCore

private struct UploadSelection: Identifiable {
    let id = UUID()
    let data: Data
    let name: String
}
private struct OpenPDF: Identifiable { let id = UUID(); let data: Data; let name: String }

struct DocumentsView: View {
    @EnvironmentObject private var store: HomeStore
    @State private var importing = false
    @State private var selection: UploadSelection?
    @State private var opened: OpenPDF?
    @State private var deleting: HouseholdDocument?
    @State private var reading = false
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                BuddyHeading(eyebrow: "The household library", title: "Keep the important things.", subtitle: "Manuals, warranties, and the paperwork that makes a home run.")
                if store.documentsUnavailable {
                    BuddyEmpty(icon: "doc.badge.gearshape", title: "Your document library isn’t connected", subtitle: "This server supports lists only. Use the HomeBuddy document server to upload and read household documents.")
                } else {
                    if let status = store.uploadStatus { Label(status, systemImage: "doc.badge.clock").font(.callout).padding(16).background(Buddy.sky.opacity(0.5), in: RoundedRectangle(cornerRadius: 12)) }
                    if store.documents.isEmpty { BuddyEmpty(icon: "doc.text", title: "A little less searching", subtitle: "Upload a PDF and keep your household paperwork together.") }
                    ForEach(store.documents) { document in documentRow(document) }
                    Text("Uploaded text is redacted before indexing. Your household can view the original file. Agent access will be available through the upcoming Muse connection.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }.padding(28)
        }.background(Buddy.paper).navigationTitle("Documents")
            .toolbar {
                ToolbarItem { Button("Refresh", systemImage: "arrow.clockwise") { Task { await store.refresh() } }.disabled(store.refreshing || store.busy) }
                ToolbarItem { Button("Upload PDF", systemImage: "plus") { importing = true }.disabled(store.busy || store.documentsUnavailable) }
            }
            .refreshable { await store.refresh() }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.pdf]) { result in read(result) }
            .sheet(item: $selection) { UploadEditor(selection: $0) }
            .sheet(item: $opened) { pdf in
                NavigationStack {
                    PDFReader(data: pdf.data).navigationTitle(pdf.name)
                        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { opened = nil } } }
                }.frame(minWidth: 340, minHeight: 540)
            }
            .confirmationDialog("Delete \(deleting?.displayName ?? "document")?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                Button("Delete document", role: .destructive) {
                    if let document = deleting { Task { do { try await store.deleteDocument(document) } catch { store.report(error) } } }
                }
            } message: { Text("The document and its search index will be removed for your household.") }
    }
    private func documentRow(_ document: HouseholdDocument) -> some View {
        HStack(alignment: .center, spacing: 16) {
            Image(systemName: "doc.text").font(.title2).padding(14).background(Buddy.sky, in: RoundedRectangle(cornerRadius: 12))
            VStack(alignment: .leading, spacing: 7) {
                Text(document.displayName).fontWeight(.semibold)
                Text(document.docType.capitalized + " · " + (document.status == "ready" ? "Ready" : "Indexing"))
                    .font(.caption).foregroundStyle(.secondary)
                if let source = document.downloadUrl.flatMap(URL.init(string:)), ["http", "https"].contains(source.scheme?.lowercased() ?? "") {
                    Link("Open source", destination: source)
                } else {
                    Button("Read PDF") { Task {
                        reading = true
                        defer { reading = false }
                        do { opened = OpenPDF(data: try await store.pdf(document), name: document.displayName) } catch { store.report(error) }
                    } }.disabled(reading || store.busy)
                }
            }
            Spacer()
            Button("Reindex for agents", systemImage: "arrow.triangle.2.circlepath") {
                Task { do { try await store.reindexDocument(document) } catch { store.report(error) } }
            }.labelStyle(.iconOnly).disabled(store.busy || document.status != "ready")
                .accessibilityLabel("Reindex \(document.displayName) for agents")
            Button(role: .destructive) { deleting = document } label: { Image(systemName: "trash").padding(8) }
                .buttonStyle(.plain).disabled(store.busy || document.status != "ready").accessibilityLabel("Delete \(document.displayName)")
        }.padding(18).background(.white, in: RoundedRectangle(cornerRadius: 18))
    }
    private func read(_ result: Result<URL, Error>) {
        do {
            let url = try result.get()
            let granted = url.startAccessingSecurityScopedResource()
            defer { if granted { url.stopAccessingSecurityScopedResource() } }
            let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
            guard size <= Multipart.maxPDFBytes else { throw ClientError.http(422, "Choose a PDF file up to 50 MB.") }
            let data = try Data(contentsOf: url)
            guard data.count <= Multipart.maxPDFBytes, data.starts(with: Data("%PDF-".utf8)) else { throw ClientError.http(422, "Choose a PDF file up to 50 MB.") }
            selection = UploadSelection(data: data, name: url.deletingPathExtension().lastPathComponent)
        } catch { store.report(error) }
    }
}

private struct UploadEditor: View {
    let selection: UploadSelection
    @EnvironmentObject private var store: HomeStore
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var docType = "manual"
    @State private var attempted = false
    @State private var error: String?
    var body: some View {
        NavigationStack {
            Form {
                TextField("Document name", text: $name).disabled(attempted)
                Picker("Document type", selection: $docType) {
                    ForEach(["manual", "warranty", "insurance", "receipt", "other"], id: \.self) { Text($0.capitalized).tag($0) }
                }.disabled(attempted)
                Text("Your PDF will be uploaded, redacted, and indexed in the background.").foregroundStyle(.secondary)
                if let error { InlineError(text: error); Text("Retry checks the same upload so it won’t be added twice.").font(.caption) }
            }.formStyle(.grouped).navigationTitle("Add to your library")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button(error == nil ? "Upload" : "Retry upload") { Task {
                            attempted = true
                            do { try await store.upload(data: selection.data, name: name, docType: docType, key: selection.id.uuidString); dismiss() }
                            catch { self.error = error.localizedDescription }
                        } }.disabled(store.busy || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || name.count > 200)
                    }
                }
        }.frame(minWidth: 340, minHeight: 290).onAppear { name = selection.name }
    }
}

#if os(macOS)
struct PDFReader: NSViewRepresentable {
    let data: Data
    func makeNSView(context: Context) -> PDFView { let view = PDFView(); view.autoScales = true; view.document = PDFDocument(data: data); return view }
    func updateNSView(_ view: PDFView, context: Context) {}
}
#else
struct PDFReader: UIViewRepresentable {
    let data: Data
    func makeUIView(context: Context) -> PDFView { let view = PDFView(); view.autoScales = true; view.document = PDFDocument(data: data); return view }
    func updateUIView(_ view: PDFView, context: Context) {}
}
#endif
