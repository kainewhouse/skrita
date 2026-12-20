import SwiftUI
import SkritaCore

struct HistoryWindow {
    var span = "28d"
    var end = Calendar.current.startOfDay(for: Date())
    var key: String { "\(span)|\(endKey)" }
    var endKey: String { ActivitySearchQuery.day(end, in: .current) }
    var start: Date? {
        guard span != "all" else { return nil }
        if span == "ytd" { return Calendar.current.dateInterval(of: .year, for: end)?.start }
        guard let boundary = offset(-1) else { return nil }
        return Calendar.current.date(byAdding: .day, value: 1, to: boundary)
    }
    var startKey: String? { start.map { ActivitySearchQuery.day($0, in: .current) } }
    var progressRange: String {
        ["1mo":"1M","3mo":"3M","6mo":"6M","1yr":"1Y","3yr":"3Y"][span] ?? span.uppercased()
    }
    private func offset(_ direction: Int) -> Date? {
        let months = ["1mo":1, "3mo":3, "6mo":6, "1yr":12, "3yr":36, "ytd":12]
        if let m = months[span] { return Calendar.current.date(byAdding: .month, value: direction * m, to: end) }
        return Calendar.current.date(byAdding: .day, value: direction * (span == "7d" ? 7 : 28), to: end)
    }
    mutating func shift(_ direction: Int) {
        if let candidate = offset(direction) { end = min(candidate, Calendar.current.startOfDay(for: Date())) }
    }
}

struct HistoryWindowControl: View {
    @Binding var window: HistoryWindow
    var identifier = "historyRange"
    var extra = false
    @State private var editDate = false
    private let spans = [("28d","28D"), ("1mo","1M"), ("3mo","3M"), ("1yr","1Y"), ("3yr","3Y"), ("all","All")]
    private var label: String {
        guard let start = window.start else { return "All through " + window.end.formatted(date: .abbreviated, time: .omitted) }
        return start.formatted(.dateTime.month(.abbreviated).day().year(.twoDigits)) + " – " + window.end.formatted(.dateTime.month(.abbreviated).day().year(.twoDigits))
    }
    var body: some View {
        VStack(spacing: 6) {
            Picker("Range", selection: $window.span) {
                ForEach(spans, id: \.0) { pair in Text(pair.1).tag(pair.0) }
                if !spans.contains(where: { $0.0 == window.span }) {
                    Text(window.progressRange).tag(window.span)
                }
            }.pickerStyle(.segmented).accessibilityIdentifier(identifier)
            HStack(spacing: 4) {
                if window.span != "all" {
                    Button { window.shift(-1) } label: { Image(systemName: "chevron.left").frame(width: 32, height: 40) }
                        .accessibilityLabel(window.span == "28d" ? "Previous 28 days" : "Previous period")
                }
                Spacer(minLength: 0)
                Button { editDate = true } label: {
                    Label(label, systemImage: "calendar").font(.subheadline.weight(.medium)).minimumScaleFactor(0.8)
                }.accessibilityHint("Choose the end date").accessibilityIdentifier("historyDates")
                Spacer(minLength: 0)
                if window.span != "all" {
                    Button { window.shift(1) } label: { Image(systemName: "chevron.right").frame(width: 32, height: 40) }
                        .accessibilityLabel(window.span == "28d" ? "Next 28 days" : "Next period")
                        .disabled(Calendar.current.isDateInToday(window.end))
                }
            }.buttonStyle(.borderless)
        }
        .sheet(isPresented: $editDate) {
            NavigationStack {
                Form {
                    DatePicker("Through", selection: $window.end, in: ...Date(), displayedComponents: .date).datePickerStyle(.graphical)
                    Button("End today") { window.end = Calendar.current.startOfDay(for: Date()); editDate = false }
                    if extra {
                        Section("More ranges") {
                            ForEach([("7d","7 days"), ("6mo","6 months"), ("ytd","Year to date")], id: \.0) { pair in
                                Button(pair.1) { window.span = pair.0; editDate = false }
                            }
                        }
                    }
                }.navigationTitle("End date").navigationBarTitleDisplayMode(.inline)
                    .toolbar { Button("Done") { editDate = false } }
            }
        }
    }
}
