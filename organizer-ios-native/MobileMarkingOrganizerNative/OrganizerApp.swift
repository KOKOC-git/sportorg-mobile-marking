import SwiftUI

struct Organizer: Codable {
    let organizerId: String
    let email: String
    let displayName: String?
    let organization: String?

    enum CodingKeys: String, CodingKey {
        case email, organization
        case organizerId = "organizer_id"
        case displayName = "display_name"
    }
}

struct OrganizerEvent: Codable, Identifiable, Hashable {
    let eventId: String
    let eventName: String
    let startDate: String?
    let location: String?
    let eventToken: String
    let serverUrl: String?

    var id: String { eventId }
    enum CodingKeys: String, CodingKey {
        case eventId = "event_id"
        case eventName = "event_name"
        case startDate = "start_date"
        case location
        case eventToken = "event_token"
        case serverUrl = "server_url"
    }
}

struct LiveParticipant: Codable, Identifiable {
    let participantId: String
    let bibNumber: Int?
    let lastName: String?
    let firstName: String?
    let groupName: String?
    let organization: String?
    let courseId: String?
    let actualStartTime: String?
    let firstMarkTime: String?
    let finishTime: String?
    let marksCount: Int?
    let trackPointsCount: Int?
    let status: String?

    var id: String { participantId }
    var name: String { [lastName, firstName].compactMap { $0 }.joined(separator: " ") }
    var started: Bool { actualStartTime != nil || firstMarkTime != nil }
    var finished: Bool { finishTime != nil }

    enum CodingKeys: String, CodingKey {
        case participantId = "participant_id"
        case bibNumber = "bib_number"
        case lastName = "last_name"
        case firstName = "first_name"
        case groupName = "group_name"
        case organization, status
        case courseId = "course_id"
        case actualStartTime = "actual_start_time"
        case firstMarkTime = "first_mark_time"
        case finishTime = "finish_time"
        case marksCount = "marks_count"
        case trackPointsCount = "track_points_count"
    }
}

struct OrganizerMark: Codable, Identifiable {
    let markId: String
    let participantId: String?
    let bibNumber: Int?
    let cpId: String
    let markType: String?
    let timestampDevice: String?
    let deviceAccuracyM: Double?
    let distanceToCpM: Double?
    let status: String
    let flagsJson: String?
    let lastName: String?
    let firstName: String?
    let groupName: String?

    var id: String { markId }
    var name: String { [lastName, firstName].compactMap { $0 }.joined(separator: " ") }
    enum CodingKeys: String, CodingKey {
        case markId = "mark_id"; case participantId = "participant_id"; case bibNumber = "bib_number"
        case cpId = "cp_id"; case markType = "mark_type"; case timestampDevice = "timestamp_device"
        case deviceAccuracyM = "device_accuracy_m"; case distanceToCpM = "distance_to_cp_m"
        case status; case flagsJson = "flags_json"; case lastName = "last_name"; case firstName = "first_name"; case groupName = "group_name"
    }
}

struct LoginResponse: Codable {
    let organizerToken: String
    let organizer: Organizer
    let events: [OrganizerEvent]
    enum CodingKeys: String, CodingKey { case organizer, events; case organizerToken = "organizer_token" }
}

struct EventsResponse: Codable { let events: [OrganizerEvent] }
struct ResultsResponse: Codable { let participants: [LiveParticipant] }
struct StatusResponse: Codable { let participant: LiveParticipant }
struct IssuesResponse: Codable { let marks: [OrganizerMark] }
struct MarkResponse: Codable { let mark: OrganizerMark }
struct APIErrorResponse: Codable { let message: String? }

enum OrganizerAPIError: LocalizedError {
    case invalidServer, server(String), invalidResponse
    var errorDescription: String? {
        switch self {
        case .invalidServer: return "Проверьте адрес сервера"
        case .server(let message): return message
        case .invalidResponse: return "Сервер вернул некорректный ответ"
        }
    }
}

struct OrganizerAPI {
    let baseURL: String

    private var normalizedBaseURL: String { baseURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/")) }

    private func request<T: Decodable>(_ path: String, method: String = "GET", body: [String: String]? = nil) async throws -> T {
        guard let url = URL(string: normalizedBaseURL + path) else { throw OrganizerAPIError.invalidServer }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 15
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw OrganizerAPIError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            let message = (try? JSONDecoder().decode(APIErrorResponse.self, from: data).message) ?? "Ошибка сервера: \(http.statusCode)"
            throw OrganizerAPIError.server(message)
        }
        return try JSONDecoder().decode(T.self, from: data)
    }

    func login(email: String, password: String) async throws -> LoginResponse {
        try await request("/api/organizer/mobile/login", method: "POST", body: ["email": email, "password": password, "device_name": UIDevice.current.name])
    }

    func events(token: String) async throws -> [OrganizerEvent] {
        let encoded = token.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? token
        let response: EventsResponse = try await request("/api/organizer/mobile/events?token=\(encoded)")
        return response.events
    }

    func results(eventId: String) async throws -> [LiveParticipant] {
        let encoded = eventId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? eventId
        let response: ResultsResponse = try await request("/api/public/events/\(encoded)/results")
        return response.participants
    }

    func setParticipantStatus(token: String, eventId: String, participantId: String, status: String) async throws -> LiveParticipant {
        let response: StatusResponse = try await request("/api/organizer/mobile/participant/status", method: "POST", body: [
            "organizer_token": token, "event_id": eventId, "participant_id": participantId, "status": status
        ])
        return response.participant
    }

    func issues(token: String, eventId: String) async throws -> [OrganizerMark] {
        let tokenValue = token.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? token
        let eventValue = eventId.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? eventId
        let response: IssuesResponse = try await request("/api/organizer/mobile/issues?token=\(tokenValue)&event_id=\(eventValue)")
        return response.marks
    }

    func acceptMark(token: String, eventId: String, markId: String) async throws {
        let _: MarkResponse = try await request("/api/organizer/mobile/marks/accept", method: "POST", body: ["organizer_token": token, "event_id": eventId, "mark_id": markId])
    }
}

@MainActor
final class OrganizerStore: ObservableObject {
    @Published var serverURL = UserDefaults.standard.string(forKey: "organizer.serverURL") ?? "http://127.0.0.1:8080"
    @Published var email = UserDefaults.standard.string(forKey: "organizer.email") ?? ""
    @Published var token = UserDefaults.standard.string(forKey: "organizer.token") ?? ""
    @Published var organizer: Organizer?
    @Published var events: [OrganizerEvent] = []
    @Published var participants: [LiveParticipant] = []
    @Published var issueMarks: [OrganizerMark] = []
    @Published var isLoading = false
    @Published var errorMessage = ""

    var isLoggedIn: Bool { !token.isEmpty }

    func login(password: String) async {
        isLoading = true; errorMessage = ""
        do {
            let response = try await OrganizerAPI(baseURL: serverURL).login(email: email, password: password)
            token = response.organizerToken; organizer = response.organizer; events = response.events
            UserDefaults.standard.set(serverURL, forKey: "organizer.serverURL")
            UserDefaults.standard.set(email, forKey: "organizer.email")
            UserDefaults.standard.set(token, forKey: "organizer.token")
        } catch { errorMessage = error.localizedDescription }
        isLoading = false
    }

    func refreshEvents() async {
        guard isLoggedIn else { return }
        isLoading = true; errorMessage = ""
        do { events = try await OrganizerAPI(baseURL: serverURL).events(token: token) }
        catch { errorMessage = error.localizedDescription }
        isLoading = false
    }

    func loadResults(event: OrganizerEvent) async {
        errorMessage = ""
        do {
            let api = OrganizerAPI(baseURL: serverURL)
            participants = try await api.results(eventId: event.eventId)
            issueMarks = try await api.issues(token: token, eventId: event.eventId)
        }
        catch { errorMessage = error.localizedDescription }
    }

    func acceptMark(_ mark: OrganizerMark, event: OrganizerEvent) async -> Bool {
        isLoading = true; errorMessage = ""
        do {
            try await OrganizerAPI(baseURL: serverURL).acceptMark(token: token, eventId: event.eventId, markId: mark.markId)
            await loadResults(event: event)
            isLoading = false
            return true
        } catch {
            errorMessage = error.localizedDescription; isLoading = false; return false
        }
    }

    func setStatus(_ status: String, participant: LiveParticipant, event: OrganizerEvent) async -> Bool {
        isLoading = true; errorMessage = ""
        do {
            _ = try await OrganizerAPI(baseURL: serverURL).setParticipantStatus(token: token, eventId: event.eventId, participantId: participant.participantId, status: status)
            await loadResults(event: event)
            isLoading = false
            return true
        } catch {
            errorMessage = error.localizedDescription
            isLoading = false
            return false
        }
    }

    func logout() {
        token = ""; organizer = nil; events = []; participants = []; issueMarks = []
        UserDefaults.standard.removeObject(forKey: "organizer.token")
    }
}

struct OrganizerRootView: View {
    @EnvironmentObject private var store: OrganizerStore
    var body: some View {
        Group { if store.isLoggedIn { EventsView() } else { OrganizerLoginView() } }
            .tint(Color(red: 0.10, green: 0.35, blue: 0.88))
    }
}

struct OrganizerLoginView: View {
    @EnvironmentObject private var store: OrganizerStore
    @State private var password = ""
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    VStack(alignment: .leading, spacing: 8) {
                        Image(systemName: "figure.run.circle.fill").font(.system(size: 54)).foregroundStyle(.blue)
                        Text("Организатор").font(.largeTitle.bold())
                        Text("Управление соревнованием в реальном времени").foregroundStyle(.secondary)
                    }.padding(.top, 42)
                    VStack(spacing: 14) {
                        TextField("Адрес сервера", text: $store.serverURL).textInputAutocapitalization(.never).keyboardType(.URL)
                        TextField("Email", text: $store.email).textInputAutocapitalization(.never).keyboardType(.emailAddress)
                        SecureField("Пароль", text: $password)
                    }.textFieldStyle(.roundedBorder)
                    if !store.errorMessage.isEmpty { Label(store.errorMessage, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout) }
                    Button { Task { await store.login(password: password) } } label: {
                        HStack { Spacer(); if store.isLoading { ProgressView().tint(.white) } else { Text("Войти").bold() }; Spacer() }
                    }.buttonStyle(.borderedProminent).controlSize(.large).disabled(store.email.isEmpty || password.isEmpty || store.isLoading)
                    Text("Для iPhone укажите LAN-адрес Mac, например http://192.168.1.10:8080").font(.footnote).foregroundStyle(.secondary)
                }.padding(24)
            }.background(Color(.systemGroupedBackground))
        }
    }
}

struct EventsView: View {
    @EnvironmentObject private var store: OrganizerStore
    @State private var search = ""
    var filtered: [OrganizerEvent] { search.isEmpty ? store.events : store.events.filter { ($0.eventName + " " + ($0.location ?? "")).localizedCaseInsensitiveContains(search) } }
    var body: some View {
        NavigationStack {
            List {
                if !store.errorMessage.isEmpty { Text(store.errorMessage).foregroundStyle(.red) }
                ForEach(filtered) { event in NavigationLink(value: event) { EventRow(event: event) } }
            }
            .navigationTitle("Мероприятия")
            .searchable(text: $search, prompt: "Название или место")
            .refreshable { await store.refreshEvents() }
            .navigationDestination(for: OrganizerEvent.self) { EventOperationsView(event: $0) }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("Выйти", role: .destructive) { store.logout() } }
                ToolbarItem(placement: .topBarTrailing) { Button { Task { await store.refreshEvents() } } label: { Image(systemName: "arrow.clockwise") } }
            }
            .task { if store.events.isEmpty { await store.refreshEvents() } }
        }
    }
}

struct EventRow: View {
    let event: OrganizerEvent
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(event.eventName).font(.headline)
            HStack { Label(event.startDate?.isEmpty == false ? event.startDate! : "Дата не указана", systemImage: "calendar"); Label(event.location?.isEmpty == false ? event.location! : "Место не указано", systemImage: "mappin") }
                .font(.caption).foregroundStyle(.secondary)
        }.padding(.vertical, 5)
    }
}

struct EventOperationsView: View {
    @EnvironmentObject private var store: OrganizerStore
    let event: OrganizerEvent
    @State private var search = ""
    private var waiting: Int { store.participants.filter { !$0.started }.count }
    private var course: Int { store.participants.filter { $0.started && !$0.finished }.count }
    private var finished: Int { store.participants.filter(\.finished).count }
    private var filtered: [LiveParticipant] { search.isEmpty ? store.participants : store.participants.filter { ("\($0.bibNumber ?? 0) " + $0.name).localizedCaseInsensitiveContains(search) } }
    var body: some View {
        List {
            Section {
                HStack(spacing: 10) {
                    StatTile(value: waiting, title: "Ожидают", color: .gray)
                    StatTile(value: course, title: "На дистанции", color: .blue)
                    StatTile(value: finished, title: "Финиш", color: .green)
                }.listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            }
            Section("Контроль") {
                NavigationLink { IssueMarksView(event: event) } label: {
                    Label {
                        HStack { Text("Спорные отметки"); Spacer(); Text("\(store.issueMarks.count)").font(.headline).foregroundStyle(store.issueMarks.isEmpty ? .green : .orange) }
                    } icon: { Image(systemName: store.issueMarks.isEmpty ? "checkmark.shield.fill" : "exclamationmark.triangle.fill").foregroundStyle(store.issueMarks.isEmpty ? .green : .orange) }
                }
            }
            Section("Участники") {
                ForEach(filtered) { participant in
                    NavigationLink { ParticipantDetailView(event: event, participantId: participant.participantId) } label: {
                        HStack {
                            Text("№\(participant.bibNumber ?? 0)").font(.caption.bold()).frame(width: 48, alignment: .leading)
                            VStack(alignment: .leading) { Text(participant.name.isEmpty ? "Участник" : participant.name).font(.headline); Text(participant.groupName ?? participant.courseId ?? "Без дистанции").font(.caption).foregroundStyle(.secondary) }
                            Spacer()
                            VStack(alignment: .trailing) { Text(participant.finished ? "Финиш" : participant.started ? "На трассе" : "Ожидает").font(.caption.bold()).foregroundStyle(participant.finished ? .green : participant.started ? .blue : .secondary); Text("КП \(participant.marksCount ?? 0) · GPS \(participant.trackPointsCount ?? 0)").font(.caption2).foregroundStyle(.secondary) }
                        }.padding(.vertical, 4)
                    }
                }
            }
        }
        .navigationTitle(event.eventName)
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text: $search, prompt: "Номер или фамилия")
        .refreshable { await store.loadResults(event: event) }
        .overlay {
            if store.participants.isEmpty && store.errorMessage.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "person.3").font(.largeTitle).foregroundStyle(.secondary)
                    Text("Нет данных").font(.headline)
                    Text("Потяните вниз для обновления").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
        .task { await store.loadResults(event: event) }
    }
}

struct IssueMarksView: View {
    @EnvironmentObject private var store: OrganizerStore
    let event: OrganizerEvent
    @State private var selected: OrganizerMark?

    var body: some View {
        List {
            if store.issueMarks.isEmpty {
                Section { Label("Спорных отметок нет", systemImage: "checkmark.circle.fill").foregroundStyle(.green) }
            } else {
                Section("Требуют решения") {
                    ForEach(store.issueMarks) { mark in
                        Button { selected = mark } label: {
                            VStack(alignment: .leading, spacing: 7) {
                                HStack { Text("КП \(mark.cpId)").font(.headline); Spacer(); Text("№\(mark.bibNumber ?? 0)").font(.headline) }
                                Text(mark.name.isEmpty ? "Участник" : mark.name).foregroundStyle(.primary)
                                HStack { Text("Расстояние: \(format(mark.distanceToCpM)) м"); Text("Точность: \(format(mark.deviceAccuracyM)) м") }.font(.caption).foregroundStyle(.secondary)
                                Text(mark.status).font(.caption.bold()).foregroundStyle(.orange)
                            }.padding(.vertical, 5)
                        }.buttonStyle(.plain)
                    }
                }
            }
            if !store.errorMessage.isEmpty { Section { Text(store.errorMessage).foregroundStyle(.red) } }
        }
        .navigationTitle("Спорные отметки")
        .refreshable { await store.loadResults(event: event) }
        .sheet(item: $selected) { mark in MarkDecisionView(event: event, mark: mark) }
    }

    private func format(_ value: Double?) -> String { value.map { String(format: "%.1f", $0) } ?? "—" }
}

struct MarkDecisionView: View {
    @EnvironmentObject private var store: OrganizerStore
    @Environment(\.dismiss) private var dismiss
    let event: OrganizerEvent
    let mark: OrganizerMark

    var body: some View {
        NavigationStack {
            Form {
                Section("Отметка") {
                    LabeledContent("Участник", value: "№\(mark.bibNumber ?? 0) \(mark.name)")
                    LabeledContent("Контрольный пункт", value: mark.cpId)
                    LabeledContent("Время", value: mark.timestampDevice ?? "—")
                    LabeledContent("Тип", value: mark.markType ?? "—")
                }
                Section("Проверка GPS") {
                    LabeledContent("До КП", value: mark.distanceToCpM.map { String(format: "%.1f м", $0) } ?? "—")
                    LabeledContent("Точность", value: mark.deviceAccuracyM.map { String(format: "%.1f м", $0) } ?? "—")
                    LabeledContent("Статус", value: mark.status)
                    Text(mark.flagsJson ?? "[]").font(.caption.monospaced()).foregroundStyle(.secondary)
                }
                Section {
                    Button { Task { if await store.acceptMark(mark, event: event) { dismiss() } } } label: { Label("Принять отметку", systemImage: "checkmark.shield.fill") }.disabled(store.isLoading)
                } footer: { Text("Решение будет сохранено с флагом ADMIN_ACCEPTED. Исходные диагностические флаги останутся в истории.") }
                if !store.errorMessage.isEmpty { Section { Text(store.errorMessage).foregroundStyle(.red) } }
            }
            .navigationTitle("Решение по отметке")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Закрыть") { dismiss() } } }
            .overlay { if store.isLoading { ProgressView() } }
        }
    }
}

struct ParticipantDetailView: View {
    @EnvironmentObject private var store: OrganizerStore
    @Environment(\.dismiss) private var dismiss
    let event: OrganizerEvent
    let participantId: String
    @State private var pendingStatus = ""
    @State private var showConfirmation = false

    private var participant: LiveParticipant? { store.participants.first { $0.participantId == participantId } }

    var body: some View {
        Group {
            if let participant {
                List {
                    Section {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(participant.name.isEmpty ? "Участник" : participant.name).font(.title2.bold())
                            Text("Стартовый номер №\(participant.bibNumber ?? 0)").foregroundStyle(.secondary)
                            StatusLabel(participant: participant)
                        }.padding(.vertical, 8)
                    }
                    Section("Заявка") {
                        LabeledContent("Группа", value: participant.groupName ?? "—")
                        LabeledContent("Дистанция", value: participant.courseId ?? "—")
                        LabeledContent("Команда", value: participant.organization ?? "—")
                    }
                    Section("Данные с дистанции") {
                        LabeledContent("Отметки КП", value: "\(participant.marksCount ?? 0)")
                        LabeledContent("GPS-точки", value: "\(participant.trackPointsCount ?? 0)")
                        LabeledContent("Старт", value: participant.actualStartTime ?? participant.firstMarkTime ?? "—")
                        LabeledContent("Финиш", value: participant.finishTime ?? "—")
                    }
                    Section("Управление") {
                        if !participant.started {
                            Button { request("ON_COURSE") } label: { Label("Запустить участника", systemImage: "play.fill") }
                        }
                        Button { request("REGISTERED") } label: { Label("Вернуть в заявленные", systemImage: "arrow.uturn.backward") }
                        Button { request("DNF") } label: { Label("Не финишировал — DNF", systemImage: "flag.slash") }.foregroundStyle(.orange)
                        Button { request("DSQ") } label: { Label("Дисквалифицировать — DSQ", systemImage: "xmark.octagon") }.foregroundStyle(.red)
                        Button { request("BLOCKED") } label: { Label("Заблокировать", systemImage: "lock.fill") }.foregroundStyle(.red)
                    }
                    if !store.errorMessage.isEmpty { Section { Text(store.errorMessage).foregroundStyle(.red) } }
                }
                .confirmationDialog("Изменить статус участника?", isPresented: $showConfirmation, titleVisibility: .visible) {
                    Button(statusTitle(pendingStatus), role: pendingStatus == "DSQ" || pendingStatus == "BLOCKED" ? .destructive : nil) {
                        Task { _ = await store.setStatus(pendingStatus, participant: participant, event: event) }
                    }
                    Button("Отмена", role: .cancel) { }
                } message: { Text("Действие будет сразу синхронизировано с панелью организатора.") }
                .overlay { if store.isLoading { ProgressView().padding(24).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16)) } }
            } else {
                Text("Участник не найден").foregroundStyle(.secondary)
            }
        }
        .navigationTitle("Карточка участника")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func request(_ status: String) { pendingStatus = status; showConfirmation = true }
    private func statusTitle(_ status: String) -> String {
        ["ON_COURSE":"Запустить", "REGISTERED":"Вернуть в заявленные", "DNF":"Установить DNF", "DSQ":"Установить DSQ", "BLOCKED":"Заблокировать"][status] ?? status
    }
}

struct StatusLabel: View {
    let participant: LiveParticipant
    var body: some View {
        Label(participant.finished ? "Финишировал" : participant.started ? "На дистанции" : participant.status == "DNF" ? "DNF" : participant.status == "DSQ" ? "DSQ" : "Ожидает старта", systemImage: participant.finished ? "flag.checkered" : participant.started ? "figure.run" : "clock")
            .font(.callout.bold()).foregroundStyle(participant.finished ? .green : participant.started ? .blue : .secondary)
    }
}

struct StatTile: View {
    let value: Int; let title: String; let color: Color
    var body: some View { VStack(spacing: 5) { Text("\(value)").font(.title.bold()).foregroundStyle(color); Text(title).font(.caption).foregroundStyle(.secondary).lineLimit(1) }.frame(maxWidth: .infinity).padding(.vertical, 14).background(.background, in: RoundedRectangle(cornerRadius: 16)) }
}
