import SwiftUI
import SkritaCore

/// The written note on Insights. The server asks a model for it; the phone shows it.
struct CoachSection: View {
    @EnvironmentObject private var model: LibraryModel
    /// Today, `YYYY-MM-DD`.
    let day: String
    @State private var state: CoachState?
    @State private var error: String?
    @State private var asking = false
    /// Changes to start watching the server again after asking for a note.
    @State private var watching = 0

    private var busy: Bool { asking || state?.running == true }

    var body: some View {
        Section {
            if let note = state?.note { content(note) }
            if busy {
                HStack(spacing: 10) {
                    ProgressView()
                    Text("Writing today's note. This can take a few minutes.").font(.subheadline)
                }
            } else {
                if let problem = error ?? state?.error {
                    Text(problem).font(.caption).foregroundStyle(.orange)
                }
                if !model.isDemo, state != nil || error != nil {
                    Button(state?.note?.asOf == day ? "Write it again" : "Write today's note") {
                        Task { await ask() }
                    }
                    .accessibilityIdentifier("askCoach")
                }
            }
        } header: {
            Text("Coach")
        } footer: {
            Text(model.isDemo
                 ? "An example. With your own server, an AI model writes this from your insights."
                 : "Written by an AI model from a summary of your training, sleep and heart readings. It can be wrong, and it is not medical advice.")
        }
        .task(id: "\(model.connectionGeneration)|\(day)|\(watching)") { await watch() }
    }

    @ViewBuilder private func content(_ note: CoachNote) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if note.asOf != day {
                Text("From \(DayLabel.text(note.asOf))").font(.caption.weight(.semibold)).foregroundStyle(.orange)
            }
            Text(note.headline).font(.headline).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("coachHeadline")
            Text(note.summary).font(.subheadline)
        }.padding(.vertical, 4)
        ForEach(note.days) { item in
            VStack(alignment: .leading, spacing: 4) {
                ViewThatFits(in: .horizontal) {
                    HStack { dayTitle(item); Spacer(); effort(item) }
                    VStack(alignment: .leading, spacing: 3) { dayTitle(item); effort(item) }
                }
                Text(item.session).font(.subheadline)
                Text(item.why).font(.caption).foregroundStyle(.secondary)
            }
            .padding(.vertical, 2)
            .accessibilityElement(children: .combine)
        }
        VStack(alignment: .leading, spacing: 6) {
            Text("What would change this").font(.subheadline.weight(.semibold))
            Text(note.watch).font(.subheadline)
            Text(source(note)).font(.caption).foregroundStyle(.secondary)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("coachWatch")
    }

    private func dayTitle(_ item: CoachNote.Day) -> some View {
        Text(item.date == day ? "Today" : DayLabel.text(item.date)).font(.subheadline.weight(.semibold))
    }

    private func effort(_ item: CoachNote.Day) -> some View {
        let color: Color = switch item.effort {
        case "hard": .red
        case "moderate": .orange
        case "easy": .teal
        default: .secondary
        }
        return Text(item.effort.capitalized + (item.minutes > 0 ? " · \(item.minutes) min" : ""))
            .font(.caption.weight(.semibold)).foregroundStyle(color)
    }

    private func source(_ note: CoachNote) -> String {
        guard !model.isDemo, let written = note.written else { return note.model }
        return "\(note.model), \(written.formatted(date: .omitted, time: .shortened))"
    }

    private func ask() async {
        guard !busy else { return }
        asking = true
        defer { asking = false }
        error = nil
        do {
            state = try await model.askCoach(asOf: day)
            watching += 1
        } catch { report(error) }
    }

    /// Reads the note, then follows one that is being written until it is done.
    private func watch() async {
        do {
            while !Task.isCancelled {
                let current = try await model.coach()
                guard !Task.isCancelled else { return }
                state = current
                error = nil
                guard current.running else { return }
                try await Task.sleep(for: .seconds(3))
            }
        } catch { if !Task.isCancelled { report(error) } }
    }

    private func report(_ problem: Error) {
        if problem is CancellationError { return }
        if case APIError.cancelled = problem { return }
        error = model.describe(problem)
        // Without this a lost connection would leave the spinner up with nothing watching.
        if let last = state, last.running { state = CoachState.stopped(last) }
    }
}

enum DayLabel {
    /// "Tuesday, Apr 14" for a server day, whatever the phone's timezone.
    static func text(_ day: String) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .gmt
        let parts = day.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3,
              let date = calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2])) else { return day }
        var style = Date.FormatStyle.dateTime.weekday(.wide).month(.abbreviated).day()
        style.timeZone = .gmt
        return date.formatted(style)
    }
}
