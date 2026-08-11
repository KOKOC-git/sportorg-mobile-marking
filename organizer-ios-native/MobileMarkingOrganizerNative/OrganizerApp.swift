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

struct LoginResponse: Codable {
    let organizerToken: String
    let organizer: Organizer
    let events: [OrganizerEvent]
    enum CodingKeys: String, CodingKey { case organizer, events; case organizerToken = "organizer_token" }
}

struct EventsResponse: Codable { let events: [OrganizerEvent] }
struct ResultsResponse: Codable { let participants: [LiveParticipant] }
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
}

@MainActor
final class OrganizerStore: ObservableObject {
    @Published var serverURL = UserDefaults.standard.string(forKey: "organizer.serverURL") ?? "http://127.0.0.1:8080"
    @Published var email = UserDefaults.standard.string(forKey: "organizer.email") ?? ""
    @Published var token = UserDefaults.standard.string(forKey: "organizer.token") ?? ""
    @Published var organizer: Organizer?
    @Published var events: [OrganizerEvent] = []
    @Published var participants: [LiveParticipant] = []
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
        do { participants = try await OrganizerAPI(baseURL: serverURL).results(eventId: event.eventId) }
        catch { errorMessage = error.localizedDescription }
    }

    func logout() {
        token = ""; organizer = nil; events = []; participants = []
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
            Section("Участники") {
                ForEach(filtered) { participant in
                    HStack {
                        Text("№\(participant.bibNumber ?? 0)").font(.caption.bold()).frame(width: 48, alignment: .leading)
                        VStack(alignment: .leading) { Text(participant.name.isEmpty ? "Участник" : participant.name).font(.headline); Text(participant.groupName ?? participant.courseId ?? "Без дистанции").font(.caption).foregroundStyle(.secondary) }
                        Spacer()
                        VStack(alignment: .trailing) { Text(participant.finished ? "Финиш" : participant.started ? "На трассе" : "Ожидает").font(.caption.bold()).foregroundStyle(participant.finished ? .green : participant.started ? .blue : .secondary); Text("КП \(participant.marksCount ?? 0) · GPS \(participant.trackPointsCount ?? 0)").font(.caption2).foregroundStyle(.secondary) }
                    }.padding(.vertical, 4)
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

struct StatTile: View {
    let value: Int; let title: String; let color: Color
    var body: some View { VStack(spacing: 5) { Text("\(value)").font(.title.bold()).foregroundStyle(color); Text(title).font(.caption).foregroundStyle(.secondary).lineLimit(1) }.frame(maxWidth: .infinity).padding(.vertical, 14).background(.background, in: RoundedRectangle(cornerRadius: 16)) }
}
