import SwiftUI
import SkritaCore

struct RenameActivity: View {
    @EnvironmentObject private var model: LibraryModel
    @Environment(\.dismiss) private var dismiss
    @FocusState private var focused: Bool
    let activity: ActivitySummary
    @State private var metadata: ActivityMetadata?
    @State private var draft = ""
    @State private var error: String?
    @State private var saving = false
    @State private var conflict = false

    private var trimmed: String { draft.trimmingCharacters(in: .whitespacesAndNewlines) }
    private func currentTitle(_ metadata: ActivityMetadata) -> String {
        metadata.overrides.name ?? activity.automaticTitle ?? metadata.effective.name ?? activity.name
    }
    private var valid: Bool {
        guard let metadata else { return false }
        return !saving && !conflict && !trimmed.isEmpty && trimmed.unicodeScalars.count <= 200
            && trimmed != currentTitle(metadata)
    }

    var body: some View {
        NavigationStack {
            Form {
                if let metadata {
                    Section {
                        HStack {
                            TextField("Display name", text: $draft, axis: .vertical)
                                .focused($focused).lineLimit(1...4)
                                .accessibilityIdentifier("activityNameField")
                            if !draft.isEmpty {
                                Button { draft = ""; focused = true } label: {
                                    Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary)
                                        .frame(width: 36, height: 36)
                                }.buttonStyle(.plain).accessibilityLabel("Clear display name")
                            }
                        }.disabled(saving)
                        if trimmed.unicodeScalars.count > 200 {
                            Text("Use 200 characters or fewer.").foregroundStyle(.red)
                        }
                    } header: { Text("Display name") } footer: {
                        Text("Only the name in Skrita changes. Your recording, stats and personal records stay the same.")
                    }
                    if let source = metadata.source.name {
                        Section(activity.automaticTitle == nil ? "Original name" : "Automatic title") {
                            Text(activity.automaticTitle ?? source).foregroundStyle(.secondary)
                            if metadata.overrides.name != nil {
                                Button(activity.automaticTitle == nil ? "Restore original name" : "Restore automatic title") {
                                    submit(nil)
                                }.disabled(saving || conflict)
                            }
                        }
                    }
                } else if error == nil {
                    ProgressView("Loading name")
                }
                if let error {
                    Section {
                        Text(error).foregroundStyle(.secondary)
                        if metadata == nil || conflict {
                            Button("Reload name") { Task { await load() } }
                        }
                    }
                }
            }
            .navigationTitle("Rename activity").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }.disabled(saving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    if saving { ProgressView() }
                    else { Button("Save") { submit(trimmed) }.disabled(!valid) }
                }
            }
        }
        .interactiveDismissDisabled(saving)
        .task { await load() }
        .onChange(of: model.connectionGeneration) { dismiss() }
    }

    private func load() async {
        error = nil
        do {
            let result = try await model.activityMetadata(activity.id)
            metadata = result
            draft = currentTitle(result)
            conflict = false
            focused = true
        } catch { self.error = model.describe(error) }
    }

    private func submit(_ name: String?) {
        guard let metadata, !saving else { return }
        saving = true
        error = nil
        Task {
            defer { saving = false }
            do {
                try await model.saveActivityName(metadata, name: name)
                dismiss()
            } catch APIError.http(409) {
                conflict = true
                error = "This activity changed elsewhere. Reload its latest name before editing again."
            } catch { self.error = model.describe(error) }
        }
    }
}
