import SwiftUI
import SkritaCore

/// The owner's own log on Insights: strength work and anything else the watch missed.
struct SessionLogSection: View {
    @EnvironmentObject private var model: LibraryModel
    private enum Sheet: String, Identifiable {
        case session, about
        var id: String { rawValue }
    }
    /// Today, `YYYY-MM-DD`.
    let day: String
    /// Called after a change, because the advice depends on the log.
    let changed: () -> Void
    @State private var log: SessionLog?
    @State private var error: String?
    @State private var sheet: Sheet?
    @State private var showAll = false

    var body: some View {
        Section {
            if !model.isDemo {
                Button("Log a session", systemImage: "plus") { sheet = .session }
                    .accessibilityIdentifier("logSession")
                    // On this one row: a sheet on the section closes again at once.
                    .sheet(item: $sheet) { shown in
                        switch shown {
                        case .session: LogSessionSheet { saved() }
                        case .about: AboutOwnerSheet(text: log?.about ?? "") { saved() }
                        }
                    }
            }
            if let log {
                let shown = showAll ? log.entries : Array(log.entries.prefix(4))
                ForEach(shown) { entry in row(entry) }
                    .onDelete(perform: model.isDemo ? nil : { delete($0.map { shown[$0].id }) })
                if log.entries.count > shown.count {
                    Button("Show all \(log.entries.count)") { showAll = true }
                }
                if model.isDemo { about(log.about) }
                else { Button { sheet = .about } label: { about(log.about) }.accessibilityIdentifier("aboutOwner") }
            }
            if let error {
                Text(error).font(.caption).foregroundStyle(.orange)
                Button("Retry") { Task { await load() } }
            }
        } header: {
            Text("Your log")
        } footer: {
            Text(model.supportsCoach
                 ? "The coach reads this, so it is sent to the AI service with your summary."
                 : "This stays in your library.")
        }
        .task(id: "\(model.connectionGeneration)|\(day)") { await load() }
    }

    private func row(_ entry: SessionLog.Entry) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(entry.text).font(.subheadline)
            Text(details(entry)).font(.caption).foregroundStyle(.secondary)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("logEntry")
    }

    private func details(_ entry: SessionLog.Entry) -> String {
        var parts = [entry.day == day ? "Today" : DayLabel.text(entry.day)]
        if entry.day > day { parts.append("Planned") }
        if entry.strength { parts.append("Strength") }
        if let minutes = entry.minutes { parts.append("\(minutes) min") }
        if let pain = entry.pain { parts.append("Pain \(pain)/10") }
        return parts.joined(separator: " · ")
    }

    private func about(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("About you").font(.subheadline.weight(.semibold)).foregroundStyle(Color.primary)
            Text(text.isEmpty ? "Add goals, injuries and your usual week." : text)
                .font(.caption).foregroundStyle(Color.secondary).lineLimit(3).multilineTextAlignment(.leading)
        }.padding(.vertical, 2)
    }

    private func saved() {
        changed()
        Task { await load() }
    }

    private func load() async {
        do {
            let result = try await model.sessionLog(today: day)
            guard !Task.isCancelled else { return }
            log = result
            error = nil
        } catch { report(error) }
    }

    private func delete(_ ids: [String]) {
        Task {
            do {
                for id in ids { try await model.deleteFromLog(id) }
                changed()
            } catch { report(error) }
            await load()
        }
    }

    private func report(_ problem: Error) {
        if Task.isCancelled || problem is CancellationError { return }
        if case APIError.cancelled = problem { return }
        error = model.describe(problem)
    }
}

/// One session, done or planned.
private struct LogSessionSheet: View {
    @EnvironmentObject private var model: LibraryModel
    @Environment(\.dismiss) private var dismiss
    let saved: () -> Void
    @State private var date = Date()
    @State private var text = ""
    @State private var strength = true
    @State private var minutes = 0
    @State private var pain = -1
    @State private var saving = false
    @State private var error: String?
    @FocusState private var focused: Bool

    private var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var valid: Bool { !saving && !trimmed.isEmpty && trimmed.unicodeScalars.count <= SessionLogDraft.textLimit }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Heavy squat and deadlift, upper body", text: $text, axis: .vertical)
                        .lineLimit(2...6).focused($focused).accessibilityIdentifier("logText")
                    Toggle("Counts as strength", isOn: $strength)
                } header: { Text("What you did") } footer: {
                    if trimmed.unicodeScalars.count > SessionLogDraft.textLimit {
                        Text("Use \(SessionLogDraft.textLimit) characters or fewer.").foregroundStyle(.red)
                    }
                }
                Section {
                    DatePicker("Day", selection: $date, displayedComponents: .date)
                    Picker("Duration", selection: $minutes) {
                        Text("Not set").tag(0)
                        ForEach(Array(stride(from: 10, through: 180, by: 5)), id: \.self) { Text("\($0) min").tag($0) }
                    }
                    Picker("Worst pain", selection: $pain) {
                        Text("Not set").tag(-1)
                        ForEach(0...10, id: \.self) { Text("\($0)/10").tag($0) }
                    }
                } footer: { Text("Pick a later day to log a plan. A log entry has no load. If you wear the watch, record a Strength activity instead or as well.") }
                if let error { Section { Text(error).foregroundStyle(.orange) } }
            }
            .navigationTitle("Log a session").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(saving) }
                ToolbarItem(placement: .confirmationAction) {
                    if saving { ProgressView() } else { Button("Save") { save() }.disabled(!valid) }
                }
            }
        }
        .interactiveDismissDisabled(saving || !trimmed.isEmpty)
        .onAppear { focused = true }
        .onChange(of: model.connectionGeneration) { dismiss() }
    }

    private func save() {
        saving = true
        error = nil
        let draft = SessionLogDraft(day: ActivitySearchQuery.day(date, in: .current), text: trimmed, strength: strength,
                                    minutes: minutes > 0 ? minutes : nil, pain: pain >= 0 ? pain : nil)
        Task {
            defer { saving = false }
            do {
                try await model.addToLog(draft)
                saved()
                dismiss()
            } catch { self.error = model.describe(error) }
        }
    }
}

private struct AboutOwnerSheet: View {
    @EnvironmentObject private var model: LibraryModel
    @Environment(\.dismiss) private var dismiss
    @State var text: String
    let saved: () -> Void
    @State private var saving = false
    @State private var error: String?

    private var tooLong: Bool { text.unicodeScalars.count > SessionLogDraft.aboutLimit }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Goals, injuries, usual week", text: $text, axis: .vertical).lineLimit(6...20)
                        .accessibilityIdentifier("aboutText")
                } footer: {
                    if tooLong { Text("Use \(SessionLogDraft.aboutLimit) characters or fewer.").foregroundStyle(.red) }
                    else { Text("For example: what you train for, what hurts, and which days you lift.") }
                }
                if let error { Section { Text(error).foregroundStyle(.orange) } }
            }
            .navigationTitle("About you").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(saving) }
                ToolbarItem(placement: .confirmationAction) {
                    if saving { ProgressView() } else { Button("Save") { save() }.disabled(tooLong) }
                }
            }
        }
        .interactiveDismissDisabled(saving)
        .onChange(of: model.connectionGeneration) { dismiss() }
    }

    private func save() {
        saving = true
        error = nil
        Task {
            defer { saving = false }
            do {
                try await model.setAbout(text)
                saved()
                dismiss()
            } catch { self.error = model.describe(error) }
        }
    }
}
