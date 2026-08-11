import SwiftUI
import MapKit
import CoreLocation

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
    let middleName: String?
    let groupName: String?
    let organization: String?
    let courseId: String?
    let birthYear: String?
    let gender: String?
    let chipNumber: String?
    let qualification: String?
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
        case middleName = "middle_name"
        case groupName = "group_name"
        case organization, status
        case courseId = "course_id"
        case birthYear = "birth_year"; case gender; case chipNumber = "chip_number"; case qualification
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

struct GPSTrackPoint: Codable, Identifiable {
    let lat: Double
    let lon: Double
    let timestampDevice: String?
    let accuracyM: Double?
    var id: String { "\(timestampDevice ?? "")-\(lat)-\(lon)" }
    var coordinate: CLLocationCoordinate2D { CLLocationCoordinate2D(latitude: lat, longitude: lon) }
    enum CodingKeys: String, CodingKey { case lat, lon; case timestampDevice = "timestamp_device"; case accuracyM = "accuracy_m" }
}

struct GPSParticipant: Codable, Identifiable {
    let participantId: String
    let bibNumber: Int?
    let name: String
    let courseId: String?
    let color: String?
    let track: [GPSTrackPoint]
    var id: String { participantId }
    var latest: GPSTrackPoint? { track.last }
    enum CodingKeys: String, CodingKey { case participantId = "participant_id"; case bibNumber = "bib_number"; case name; case courseId = "course_id"; case color, track }
}

struct OrganizerControlPoint: Codable, Identifiable {
    let cpId: String
    let cpName: String?
    let lat: Double?
    let lon: Double?
    let radiusM: Double?
    let orderIndex: Int?
    let isFinish: Int?
    let placedAt: String?
    let placementAccuracyM: Double?
    var id: String { cpId }
    var isPlaced: Bool { lat != nil && lon != nil }
    enum CodingKeys: String, CodingKey {
        case cpId = "cp_id"; case cpName = "cp_name"; case lat, lon
        case radiusM = "radius_m"; case orderIndex = "order_index"; case isFinish = "is_finish"
        case placedAt = "placed_at"; case placementAccuracyM = "placement_accuracy_m"
    }
}

struct OrganizerCourse: Codable, Identifiable, Hashable {
    let courseId: String
    let courseName: String
    let sessionDate: String?
    let sessionTime: String?
    let finishCpId: String?
    let maxCourseTimeSec: Int?
    var id: String { courseId }
    enum CodingKeys: String, CodingKey {
        case courseId = "course_id"; case courseName = "course_name"
        case sessionDate = "session_date"; case sessionTime = "session_time"
        case finishCpId = "finish_cp_id"; case maxCourseTimeSec = "max_course_time_sec"
    }
}

struct OrganizerCourseControl: Codable, Identifiable {
    let courseId: String
    let sequence: Int
    let cpId: String
    let isFinish: Int?
    let cpName: String?
    var id: String { "\(courseId)-\(cpId)" }
    enum CodingKeys: String, CodingKey {
        case courseId = "course_id"; case sequence; case cpId = "cp_id"
        case isFinish = "is_finish"; case cpName = "cp_name"
    }
}

struct LoginResponse: Codable {
    let organizerToken: String
    let organizer: Organizer
    let events: [OrganizerEvent]
    enum CodingKeys: String, CodingKey { case organizer, events; case organizerToken = "organizer_token" }
}

struct EventsResponse: Codable { let events: [OrganizerEvent] }
struct CreateEventResponse: Codable { let event: OrganizerEvent; let events: [OrganizerEvent] }
struct ResultsResponse: Codable { let participants: [LiveParticipant] }
struct StatusResponse: Codable { let participant: LiveParticipant }
struct IssuesResponse: Codable { let marks: [OrganizerMark] }
struct MarkResponse: Codable { let mark: OrganizerMark }
struct GPSResponse: Codable { let participants: [GPSParticipant] }
struct EventBundleResponse: Codable {
    let controlPoints: [OrganizerControlPoint]
    let courses: [OrganizerCourse]
    let courseControls: [OrganizerCourseControl]
    enum CodingKeys: String, CodingKey { case controlPoints = "control_points"; case courses; case courseControls = "course_controls" }
}
struct ControlPointResponse: Codable { let controlPoint: OrganizerControlPoint; enum CodingKeys: String, CodingKey { case controlPoint = "control_point" } }
struct CourseResponse: Codable { let course: OrganizerCourse }
struct CourseControlResponse: Codable { let courseControl: OrganizerCourseControl; enum CodingKeys: String, CodingKey { case courseControl = "course_control" } }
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

    func createEvent(token: String, name: String, date: String, location: String, eventType: String, startMode: String, finishCP: String, visibility: String, description: String) async throws -> CreateEventResponse {
        try await request("/api/organizer/mobile/events/create", method: "POST", body: [
            "organizer_token": token,
            "event_name": name,
            "server_url": normalizedBaseURL,
            "start_date": date,
            "location": location,
            "event_type": eventType,
            "start_mode": startMode,
            "finish_cp_id": finishCP,
            "visibility": visibility,
            "description": description,
            "max_course_time_sec": "7200",
            "after_timeout_behavior": "ACCEPT_WITH_LATE_FLAG",
            "min_mark_interval_sec": "10",
            "max_gps_accuracy_m": "100"
        ])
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

    func saveParticipant(token: String, eventId: String, participantId: String, bib: String, lastName: String, firstName: String, middleName: String, group: String, organization: String, courseId: String, birthYear: String, gender: String, chip: String, qualification: String) async throws -> LiveParticipant {
        let response: StatusResponse = try await request("/api/organizer/mobile/participants/save", method: "POST", body: [
            "organizer_token": token, "event_id": eventId, "participant_id": participantId,
            "bib_number": bib, "last_name": lastName, "first_name": firstName, "middle_name": middleName,
            "group_name": group, "organization": organization, "course_id": courseId,
            "birth_year": birthYear, "gender": gender, "chip_number": chip, "qualification": qualification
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

    func gps(event: OrganizerEvent) async throws -> [GPSParticipant] {
        let eventId = event.eventId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? event.eventId
        let token = event.eventToken.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? event.eventToken
        let response: GPSResponse = try await request("/api/events/\(eventId)/gps/live.json?token=\(token)")
        return response.participants
    }

    func eventBundle(event: OrganizerEvent) async throws -> EventBundleResponse {
        let eventId = event.eventId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? event.eventId
        let token = event.eventToken.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? event.eventToken
        return try await request("/api/events/\(eventId)?token=\(token)")
    }

    func saveControlPoint(token: String, eventId: String, cpId: String, name: String, radius: String, order: String, isFinish: Bool) async throws {
        let _: ControlPointResponse = try await request("/api/organizer/mobile/control-points/save", method: "POST", body: [
            "organizer_token": token, "event_id": eventId, "cp_id": cpId, "cp_name": name,
            "radius_m": radius, "order_index": order, "is_finish": isFinish ? "1" : "0"
        ])
    }

    func saveCourse(token: String, eventId: String, name: String, date: String, time: String, finishCP: String, maxTimeMinutes: String) async throws {
        let seconds = String((Int(maxTimeMinutes) ?? 0) * 60)
        let _: CourseResponse = try await request("/api/organizer/mobile/courses/save", method: "POST", body: [
            "organizer_token": token, "event_id": eventId, "course_name": name,
            "session_date": date, "session_time": time, "finish_cp_id": finishCP,
            "max_course_time_sec": seconds == "0" ? "" : seconds
        ])
    }

    func addCourseControl(token: String, eventId: String, courseId: String, cpId: String, isFinish: Bool) async throws {
        let _: CourseControlResponse = try await request("/api/organizer/mobile/courses/control/add", method: "POST", body: [
            "organizer_token": token, "event_id": eventId, "course_id": courseId,
            "cp_id": cpId, "is_finish": isFinish ? "1" : "0"
        ])
    }

    func placeControl(token: String, event: OrganizerEvent, cp: OrganizerControlPoint, location: CLLocation) async throws {
        let _: ControlPointResponse = try await request("/api/organizer/mobile/control-points/place", method: "POST", body: [
            "organizer_token": token, "event_id": event.eventId, "cp_id": cp.cpId,
            "lat": String(location.coordinate.latitude), "lon": String(location.coordinate.longitude),
            "accuracy_m": String(location.horizontalAccuracy), "device_name": UIDevice.current.name
        ])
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
    @Published var gpsParticipants: [GPSParticipant] = []
    @Published var controlPoints: [OrganizerControlPoint] = []
    @Published var courses: [OrganizerCourse] = []
    @Published var courseControls: [OrganizerCourseControl] = []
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

    func createEvent(name: String, date: String, location: String, eventType: String, startMode: String, finishCP: String, visibility: String, description: String) async -> OrganizerEvent? {
        isLoading = true; errorMessage = ""
        do {
            let response = try await OrganizerAPI(baseURL: serverURL).createEvent(
                token: token, name: name, date: date, location: location,
                eventType: eventType, startMode: startMode, finishCP: finishCP,
                visibility: visibility, description: description
            )
            events = response.events
            isLoading = false
            return response.event
        } catch {
            errorMessage = error.localizedDescription
            isLoading = false
            return nil
        }
    }

    func loadResults(event: OrganizerEvent) async {
        errorMessage = ""
        do {
            let api = OrganizerAPI(baseURL: serverURL)
            participants = try await api.results(eventId: event.eventId)
            issueMarks = try await api.issues(token: token, eventId: event.eventId)
            gpsParticipants = try await api.gps(event: event)
            let bundle = try await api.eventBundle(event: event)
            controlPoints = bundle.controlPoints; courses = bundle.courses; courseControls = bundle.courseControls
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

    func placeControl(_ cp: OrganizerControlPoint, event: OrganizerEvent, location: CLLocation) async -> Bool {
        isLoading = true; errorMessage = ""
        do {
            try await OrganizerAPI(baseURL: serverURL).placeControl(token: token, event: event, cp: cp, location: location)
            await loadResults(event: event); isLoading = false; return true
        } catch { errorMessage = error.localizedDescription; isLoading = false; return false }
    }

    func saveControlPoint(event: OrganizerEvent, cpId: String, name: String, radius: String, order: String, isFinish: Bool) async -> Bool {
        isLoading = true; errorMessage = ""
        do {
            try await OrganizerAPI(baseURL: serverURL).saveControlPoint(token: token, eventId: event.eventId, cpId: cpId, name: name, radius: radius, order: order, isFinish: isFinish)
            await loadResults(event: event); isLoading = false; return true
        } catch { errorMessage = error.localizedDescription; isLoading = false; return false }
    }

    func saveCourse(event: OrganizerEvent, name: String, date: String, time: String, finishCP: String, maxTimeMinutes: String) async -> Bool {
        isLoading = true; errorMessage = ""
        do {
            try await OrganizerAPI(baseURL: serverURL).saveCourse(token: token, eventId: event.eventId, name: name, date: date, time: time, finishCP: finishCP, maxTimeMinutes: maxTimeMinutes)
            await loadResults(event: event); isLoading = false; return true
        } catch { errorMessage = error.localizedDescription; isLoading = false; return false }
    }

    func addCourseControl(event: OrganizerEvent, course: OrganizerCourse, cp: OrganizerControlPoint, isFinish: Bool) async -> Bool {
        isLoading = true; errorMessage = ""
        do {
            try await OrganizerAPI(baseURL: serverURL).addCourseControl(token: token, eventId: event.eventId, courseId: course.courseId, cpId: cp.cpId, isFinish: isFinish)
            await loadResults(event: event); isLoading = false; return true
        } catch { errorMessage = error.localizedDescription; isLoading = false; return false }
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

    func saveParticipant(event: OrganizerEvent, participantId: String, bib: String, lastName: String, firstName: String, middleName: String, group: String, organization: String, courseId: String, birthYear: String, gender: String, chip: String, qualification: String) async -> Bool {
        isLoading = true; errorMessage = ""
        do {
            _ = try await OrganizerAPI(baseURL: serverURL).saveParticipant(
                token: token, eventId: event.eventId, participantId: participantId, bib: bib,
                lastName: lastName, firstName: firstName, middleName: middleName, group: group,
                organization: organization, courseId: courseId, birthYear: birthYear,
                gender: gender, chip: chip, qualification: qualification
            )
            await loadResults(event: event); isLoading = false; return true
        } catch { errorMessage = error.localizedDescription; isLoading = false; return false }
    }

    func logout() {
        token = ""; organizer = nil; events = []; participants = []; issueMarks = []; gpsParticipants = []; controlPoints = []; courses = []; courseControls = []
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
    @State private var showingCreateEvent = false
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
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button { Task { await store.refreshEvents() } } label: { Image(systemName: "arrow.clockwise") }
                    Button { showingCreateEvent = true } label: { Image(systemName: "plus") }.accessibilityLabel("Создать мероприятие")
                }
            }
            .sheet(isPresented: $showingCreateEvent) { CreateEventView() }
            .task { if store.events.isEmpty { await store.refreshEvents() } }
        }
    }
}

struct CreateEventView: View {
    @EnvironmentObject private var store: OrganizerStore
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var startDate = Date()
    @State private var hasDate = true
    @State private var location = ""
    @State private var eventType = "Ориентирование"
    @State private var startMode = "SELF_START"
    @State private var finishCP = "FINISH"
    @State private var visibility = "PUBLIC"
    @State private var description = ""

    private var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var trimmedFinishCP: String { finishCP.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var dateValue: String {
        guard hasDate else { return "" }
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: startDate)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Основное") {
                    TextField("Название соревнования", text: $name)
                    TextField("Город, район или площадка", text: $location)
                    Picker("Тип", selection: $eventType) {
                        ForEach(["Ориентирование", "Бег", "Туризм", "Лыжные гонки"], id: \.self) { Text($0) }
                    }
                    Toggle("Указать дату", isOn: $hasDate)
                    if hasDate { DatePicker("Дата старта", selection: $startDate, displayedComponents: .date) }
                }
                Section("Проведение") {
                    Picker("Старт", selection: $startMode) {
                        Text("Самостарт").tag("SELF_START")
                        Text("По протоколу").tag("PROTOCOL_START")
                    }
                    TextField("Код финишного КП", text: $finishCP).textInputAutocapitalization(.characters)
                    Picker("Доступ", selection: $visibility) {
                        Text("Публичное").tag("PUBLIC")
                        Text("Скрытое").tag("PRIVATE")
                    }
                }
                Section("Описание") {
                    TextField("Информация для участников", text: $description, axis: .vertical).lineLimit(3...7)
                }
                if !store.errorMessage.isEmpty {
                    Section { Label(store.errorMessage, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red) }
                }
            }
            .navigationTitle("Новое мероприятие")
            .navigationBarTitleDisplayMode(.inline)
            .interactiveDismissDisabled(store.isLoading)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Отмена") { dismiss() }.disabled(store.isLoading) }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Создать") {
                        Task {
                            let created = await store.createEvent(
                                name: trimmedName, date: dateValue,
                                location: location.trimmingCharacters(in: .whitespacesAndNewlines),
                                eventType: eventType, startMode: startMode,
                                finishCP: trimmedFinishCP, visibility: visibility,
                                description: description.trimmingCharacters(in: .whitespacesAndNewlines)
                            )
                            if created != nil { dismiss() }
                        }
                    }
                    .disabled(trimmedName.isEmpty || trimmedFinishCP.isEmpty || store.isLoading)
                }
            }
            .overlay { if store.isLoading { ProgressView().controlSize(.large) } }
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
    @State private var showingCreateParticipant = false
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
                NavigationLink { OrganizerGPSMapView(event: event) } label: {
                    Label {
                        HStack { Text("GPS-карта"); Spacer(); Text("\(store.gpsParticipants.count)").font(.headline).foregroundStyle(.blue) }
                    } icon: { Image(systemName: "map.fill").foregroundStyle(.blue) }
                }
                NavigationLink { ControlPointsView(event: event) } label: {
                    Label {
                        HStack { Text("Контрольные пункты"); Spacer(); Text("\(store.controlPoints.filter(\.isPlaced).count)/\(store.controlPoints.count)").font(.headline) }
                    } icon: { Image(systemName: "mappin.and.ellipse").foregroundStyle(store.controlPoints.allSatisfy(\.isPlaced) ? .green : .orange) }
                }
                NavigationLink { CoursesView(event: event) } label: {
                    Label {
                        HStack { Text("Дистанции"); Spacer(); Text("\(store.courses.count)").font(.headline).foregroundStyle(.blue) }
                    } icon: { Image(systemName: "point.topleft.down.to.point.bottomright.curvepath").foregroundStyle(.blue) }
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
        .toolbar { Button { showingCreateParticipant = true } label: { Image(systemName: "person.badge.plus") }.accessibilityLabel("Добавить участника") }
        .sheet(isPresented: $showingCreateParticipant) { ParticipantEditorView(event: event, participant: nil) }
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

struct ControlPointsView: View {
    @EnvironmentObject private var store: OrganizerStore
    let event: OrganizerEvent
    @State private var search = ""
    @State private var showingCreate = false
    private var filtered: [OrganizerControlPoint] { search.isEmpty ? store.controlPoints : store.controlPoints.filter { ($0.cpId + " " + ($0.cpName ?? "")).localizedCaseInsensitiveContains(search) } }

    var body: some View {
        List {
            Section {
                HStack {
                    VStack(alignment: .leading) { Text("\(store.controlPoints.filter(\.isPlaced).count)").font(.title.bold()).foregroundStyle(.green); Text("поставлено").font(.caption).foregroundStyle(.secondary) }
                    Spacer()
                    VStack(alignment: .trailing) { Text("\(store.controlPoints.filter { !$0.isPlaced }.count)").font(.title.bold()).foregroundStyle(.orange); Text("без координат").font(.caption).foregroundStyle(.secondary) }
                }.padding(.vertical, 6)
            }
            Section("КП соревнования") {
                ForEach(filtered.sorted { ($0.orderIndex ?? 999_999) < ($1.orderIndex ?? 999_999) }) { cp in
                    NavigationLink { ControlPointPlacementView(event: event, cpId: cp.cpId) } label: { VStack(alignment: .leading, spacing: 7) {
                        HStack {
                            Image(systemName: cp.isPlaced ? "checkmark.circle.fill" : "exclamationmark.circle.fill").foregroundStyle(cp.isPlaced ? .green : .orange)
                            Text("КП \(cp.cpId)").font(.headline)
                            if cp.isFinish == 1 { Text("ФИНИШ").font(.caption2.bold()).padding(.horizontal, 6).padding(.vertical, 3).background(.green.opacity(0.15), in: Capsule()).foregroundStyle(.green) }
                            Spacer(); Text(cp.cpName ?? "").foregroundStyle(.secondary)
                        }
                        if cp.isPlaced {
                            Text(String(format: "%.6f, %.6f", cp.lat ?? 0, cp.lon ?? 0)).font(.caption.monospaced())
                            HStack { Text("Радиус: \(Int(cp.radiusM ?? 0)) м"); Text("Точность: \(cp.placementAccuracyM.map { String(format: "%.1f м", $0) } ?? "—")") }.font(.caption).foregroundStyle(.secondary)
                            if let placedAt = cp.placedAt, !placedAt.isEmpty { Text("Поставлен: \(placedAt)").font(.caption2).foregroundStyle(.secondary) }
                        } else { Text("Координаты постановки не назначены").font(.caption).foregroundStyle(.orange) }
                    }.padding(.vertical, 5) }
                }
            }
        }
        .navigationTitle("Контрольные пункты")
        .searchable(text: $search, prompt: "Номер или название КП")
        .refreshable { await store.loadResults(event: event) }
        .toolbar { Button { showingCreate = true } label: { Image(systemName: "plus") }.accessibilityLabel("Добавить КП") }
        .sheet(isPresented: $showingCreate) { CreateControlPointView(event: event) }
    }
}

struct CreateControlPointView: View {
    @EnvironmentObject private var store: OrganizerStore
    @Environment(\.dismiss) private var dismiss
    let event: OrganizerEvent
    @State private var cpId = ""
    @State private var name = ""
    @State private var radius = "35"
    @State private var order = ""
    @State private var isFinish = false
    private var valid: Bool { !cpId.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && (Double(radius) ?? 0) > 0 }
    var body: some View {
        NavigationStack {
            Form {
                Section("Контрольный пункт") {
                    TextField("Номер или код, например 31", text: $cpId).textInputAutocapitalization(.characters)
                    TextField("Название", text: $name)
                    TextField("Радиус отметки, м", text: $radius).keyboardType(.decimalPad)
                    TextField("Порядок в общем списке", text: $order).keyboardType(.numberPad)
                    Toggle("Это финиш", isOn: $isFinish)
                }
                Section { Text("После создания откройте КП и запишите его координаты с GPS iPhone.").font(.footnote).foregroundStyle(.secondary) }
                if !store.errorMessage.isEmpty { Section { Text(store.errorMessage).foregroundStyle(.red) } }
            }
            .navigationTitle("Новый КП").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Отмена") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Добавить") { Task {
                    let ok = await store.saveControlPoint(event: event, cpId: cpId.trimmingCharacters(in: .whitespacesAndNewlines), name: name.trimmingCharacters(in: .whitespacesAndNewlines), radius: radius, order: order, isFinish: isFinish)
                    if ok { dismiss() }
                } }.disabled(!valid || store.isLoading) }
            }
        }
    }
}

struct CoursesView: View {
    @EnvironmentObject private var store: OrganizerStore
    let event: OrganizerEvent
    @State private var showingCreate = false
    var body: some View {
        List {
            if store.courses.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "figure.run").font(.largeTitle).foregroundStyle(.secondary)
                    Text("Нет дистанций").font(.headline)
                    Text("Создайте дистанцию и добавьте в неё контрольные пункты.").font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center)
                }.frame(maxWidth: .infinity).padding(.vertical, 30)
            }
            ForEach(store.courses) { course in
                NavigationLink { CourseDetailView(event: event, courseId: course.courseId) } label: {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack { Text(course.courseName).font(.headline); Spacer(); Text("\(store.courseControls.filter { $0.courseId == course.courseId }.count) КП").font(.caption.bold()).foregroundStyle(.blue) }
                        HStack {
                            if let date = course.sessionDate, !date.isEmpty { Label(date, systemImage: "calendar") }
                            if let time = course.sessionTime, !time.isEmpty { Label(time, systemImage: "clock") }
                            if let finish = course.finishCpId, !finish.isEmpty { Label("Финиш \(finish)", systemImage: "flag.checkered") }
                        }.font(.caption).foregroundStyle(.secondary)
                    }.padding(.vertical, 5)
                }
            }
        }
        .navigationTitle("Дистанции")
        .toolbar { Button { showingCreate = true } label: { Image(systemName: "plus") }.accessibilityLabel("Создать дистанцию") }
        .sheet(isPresented: $showingCreate) { CreateCourseView(event: event) }
        .refreshable { await store.loadResults(event: event) }
    }
}

struct CreateCourseView: View {
    @EnvironmentObject private var store: OrganizerStore
    @Environment(\.dismiss) private var dismiss
    let event: OrganizerEvent
    @State private var name = ""
    @State private var date = ""
    @State private var time = ""
    @State private var finishCP = ""
    @State private var maxMinutes = "120"
    var body: some View {
        NavigationStack {
            Form {
                Section("Дистанция") {
                    TextField("Название, например М14", text: $name)
                    TextField("Дата YYYY-MM-DD", text: $date).keyboardType(.numbersAndPunctuation)
                    TextField("Время старта HH:MM", text: $time).keyboardType(.numbersAndPunctuation)
                    TextField("Контрольное время, минут", text: $maxMinutes).keyboardType(.numberPad)
                    Picker("Финишный КП", selection: $finishCP) {
                        Text("Назначить позже").tag("")
                        ForEach(store.controlPoints) { Text("КП \($0.cpId) · \($0.cpName ?? "")").tag($0.cpId) }
                    }
                }
                if store.controlPoints.isEmpty { Section { Text("Сначала можно создать дистанцию, затем добавить КП и назначить их в нужном порядке.").font(.footnote).foregroundStyle(.secondary) } }
                if !store.errorMessage.isEmpty { Section { Text(store.errorMessage).foregroundStyle(.red) } }
            }
            .navigationTitle("Новая дистанция").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Отмена") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Создать") { Task {
                    let ok = await store.saveCourse(event: event, name: name.trimmingCharacters(in: .whitespacesAndNewlines), date: date, time: time, finishCP: finishCP, maxTimeMinutes: maxMinutes)
                    if ok { dismiss() }
                } }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || store.isLoading) }
            }
        }
    }
}

struct CourseDetailView: View {
    @EnvironmentObject private var store: OrganizerStore
    let event: OrganizerEvent
    let courseId: String
    @State private var showingAdd = false
    private var course: OrganizerCourse? { store.courses.first { $0.courseId == courseId } }
    private var controls: [OrganizerCourseControl] { store.courseControls.filter { $0.courseId == courseId }.sorted { $0.sequence < $1.sequence } }
    var body: some View {
        List {
            if let course {
                Section("Параметры") {
                    LabeledContent("Код", value: course.courseId)
                    if let seconds = course.maxCourseTimeSec { LabeledContent("Контрольное время", value: "\(seconds / 60) мин") }
                    LabeledContent("Финиш", value: course.finishCpId?.isEmpty == false ? course.finishCpId! : "Не назначен")
                }
                Section("Порядок прохождения") {
                    if controls.isEmpty { Text("КП ещё не добавлены").foregroundStyle(.secondary) }
                    ForEach(controls) { control in
                        HStack {
                            Text("\(control.sequence)").font(.caption.bold()).frame(width: 28).padding(6).background(.blue.opacity(0.12), in: Circle())
                            VStack(alignment: .leading) { Text("КП \(control.cpId)").font(.headline); if let name = store.controlPoints.first(where: { $0.cpId == control.cpId })?.cpName, !name.isEmpty { Text(name).font(.caption).foregroundStyle(.secondary) } }
                            Spacer(); if control.isFinish == 1 { Image(systemName: "flag.checkered").foregroundStyle(.green) }
                        }
                    }
                }
            }
        }
        .navigationTitle(course?.courseName ?? "Дистанция")
        .toolbar { Button { showingAdd = true } label: { Label("Добавить КП", systemImage: "plus") } }
        .sheet(isPresented: $showingAdd) { if let course { AddCourseControlView(event: event, course: course) } }
    }
}

struct AddCourseControlView: View {
    @EnvironmentObject private var store: OrganizerStore
    @Environment(\.dismiss) private var dismiss
    let event: OrganizerEvent
    let course: OrganizerCourse
    @State private var selectedCP = ""
    @State private var isFinish = false
    private var available: [OrganizerControlPoint] { store.controlPoints.filter { cp in !store.courseControls.contains { $0.courseId == course.courseId && $0.cpId == cp.cpId } } }
    var body: some View {
        NavigationStack {
            Form {
                Section("Следующий КП") {
                    Picker("Контрольный пункт", selection: $selectedCP) {
                        Text("Выберите КП").tag("")
                        ForEach(available) { Text("КП \($0.cpId) · \($0.cpName ?? "")").tag($0.cpId) }
                    }
                    Toggle("Завершает дистанцию", isOn: $isFinish)
                }
                if available.isEmpty { Section { Text("Все созданные КП уже входят в эту дистанцию.").foregroundStyle(.secondary) } }
                if !store.errorMessage.isEmpty { Section { Text(store.errorMessage).foregroundStyle(.red) } }
            }
            .navigationTitle("Добавить КП").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Отмена") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Добавить") { if let cp = available.first(where: { $0.cpId == selectedCP }) { Task {
                    let ok = await store.addCourseControl(event: event, course: course, cp: cp, isFinish: isFinish)
                    if ok { dismiss() }
                } } }.disabled(selectedCP.isEmpty || store.isLoading) }
            }
        }
    }
}

@MainActor
final class PlacementLocationService: NSObject, ObservableObject, @preconcurrency CLLocationManagerDelegate {
    @Published var location: CLLocation?
    @Published var errorMessage = ""
    @Published var isUpdating = false
    private let manager = CLLocationManager()

    override init() { super.init(); manager.delegate = self; manager.desiredAccuracy = kCLLocationAccuracyBest }
    func start() { errorMessage = ""; isUpdating = true; manager.requestWhenInUseAuthorization(); manager.startUpdatingLocation() }
    func stop() { manager.stopUpdatingLocation(); isUpdating = false }
    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let latest = locations.last, latest.horizontalAccuracy >= 0 else { return }
        location = latest
        if latest.horizontalAccuracy <= 10 { stop() }
    }
    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) { errorMessage = error.localizedDescription; isUpdating = false }
    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if manager.authorizationStatus == .denied || manager.authorizationStatus == .restricted { errorMessage = "Доступ к геолокации запрещён"; isUpdating = false }
    }
}

struct ControlPointPlacementView: View {
    @EnvironmentObject private var store: OrganizerStore
    @StateObject private var locationService = PlacementLocationService()
    let event: OrganizerEvent
    let cpId: String
    @State private var showConfirmation = false

    private var cp: OrganizerControlPoint? { store.controlPoints.first { $0.cpId == cpId } }
    var body: some View {
        Form {
            if let cp {
                Section("Контрольный пункт") {
                    LabeledContent("Номер", value: cp.cpId)
                    LabeledContent("Название", value: cp.cpName ?? "—")
                    LabeledContent("Радиус", value: "\(Int(cp.radiusM ?? 0)) м")
                    LabeledContent("Текущий статус", value: cp.isPlaced ? "Поставлен" : "Без координат")
                    if cp.isPlaced { Text(String(format: "%.6f, %.6f", cp.lat ?? 0, cp.lon ?? 0)).font(.caption.monospaced()) }
                }
                Section("Геолокация iPhone") {
                    if let location = locationService.location {
                        LabeledContent("Широта", value: String(format: "%.7f", location.coordinate.latitude))
                        LabeledContent("Долгота", value: String(format: "%.7f", location.coordinate.longitude))
                        LabeledContent("Точность", value: String(format: "%.1f м", location.horizontalAccuracy))
                        if location.horizontalAccuracy > 20 { Text("Точность пока низкая. Подождите под открытым небом.").font(.caption).foregroundStyle(.orange) }
                    } else { Text("Нажмите «Получить координаты» и дождитесь устойчивой точности.").foregroundStyle(.secondary) }
                    Button { locationService.start() } label: { Label(locationService.isUpdating ? "Уточняем координаты…" : "Получить координаты", systemImage: "location.fill") }
                    if locationService.isUpdating { ProgressView() }
                }
                Section {
                    Button { showConfirmation = true } label: { Label(cp.isPlaced ? "Обновить постановку КП" : "Поставить КП здесь", systemImage: "mappin.and.ellipse") }
                        .disabled(locationService.location == nil || store.isLoading)
                } footer: { Text("Координаты будут сразу использоваться для проверки отметок участников.") }
            }
            if !locationService.errorMessage.isEmpty { Section { Text(locationService.errorMessage).foregroundStyle(.red) } }
            if !store.errorMessage.isEmpty { Section { Text(store.errorMessage).foregroundStyle(.red) } }
        }
        .navigationTitle("Постановка КП")
        .confirmationDialog("Сохранить координаты КП?", isPresented: $showConfirmation, titleVisibility: .visible) {
            Button("Сохранить") { if let cp, let location = locationService.location { Task { _ = await store.placeControl(cp, event: event, location: location) } } }
            Button("Отмена", role: .cancel) { }
        } message: { Text("Проверьте точность перед сохранением.") }
        .onDisappear { locationService.stop() }
        .overlay { if store.isLoading { ProgressView().padding().background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14)) } }
    }
}

struct OrganizerGPSMapView: View {
    @EnvironmentObject private var store: OrganizerStore
    let event: OrganizerEvent
    @State private var region = MKCoordinateRegion(center: CLLocationCoordinate2D(latitude: 56.01, longitude: 92.85), span: MKCoordinateSpan(latitudeDelta: 0.12, longitudeDelta: 0.12))
    @State private var selectedId: String?

    private var visible: [GPSParticipant] { store.gpsParticipants.filter { $0.latest != nil } }

    var body: some View {
        ZStack(alignment: .bottom) {
            Map(coordinateRegion: $region, annotationItems: visible) { participant in
                MapAnnotation(coordinate: participant.latest!.coordinate) {
                    Button { selectedId = participant.id } label: {
                        VStack(spacing: 2) {
                            Text("№\(participant.bibNumber ?? 0)").font(.caption2.bold()).foregroundStyle(.white).padding(.horizontal, 6).padding(.vertical, 4).background(color(participant.color), in: Capsule())
                            Image(systemName: "location.circle.fill").font(.title2).foregroundStyle(color(participant.color)).background(Circle().fill(.white))
                        }
                    }
                }
            }.ignoresSafeArea(edges: .bottom)

            if let selected = visible.first(where: { $0.id == selectedId }) {
                VStack(alignment: .leading, spacing: 6) {
                    HStack { Text("№\(selected.bibNumber ?? 0) \(selected.name)").font(.headline); Spacer(); Button { selectedId = nil } label: { Image(systemName: "xmark.circle.fill") } }
                    Text("\(selected.courseId ?? "Без дистанции") · точек: \(selected.track.count)").font(.caption).foregroundStyle(.secondary)
                    if let point = selected.latest { Text("Последняя позиция: \(point.timestampDevice ?? "—") · точность \(point.accuracyM.map { String(format: "%.0f м", $0) } ?? "—")").font(.caption2).foregroundStyle(.secondary) }
                }.padding().background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18)).padding()
            } else if visible.isEmpty {
                Text("GPS-позиции ещё не поступали").font(.callout.bold()).padding().background(.regularMaterial, in: Capsule()).padding()
            }
        }
        .navigationTitle("GPS · \(event.eventName)")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button { fitAll() } label: { Image(systemName: "scope") }
                Button { Task { await store.loadResults(event: event); fitAll() } } label: { Image(systemName: "arrow.clockwise") }
            }
        }
        .onAppear { fitAll() }
    }

    private func fitAll() {
        let points = visible.compactMap(\.latest)
        guard let first = points.first else { return }
        let minLat = points.map(\.lat).min() ?? first.lat, maxLat = points.map(\.lat).max() ?? first.lat
        let minLon = points.map(\.lon).min() ?? first.lon, maxLon = points.map(\.lon).max() ?? first.lon
        region = MKCoordinateRegion(center: CLLocationCoordinate2D(latitude: (minLat + maxLat) / 2, longitude: (minLon + maxLon) / 2), span: MKCoordinateSpan(latitudeDelta: max(0.01, (maxLat - minLat) * 1.4), longitudeDelta: max(0.01, (maxLon - minLon) * 1.4)))
    }

    private func color(_ hex: String?) -> Color {
        let clean = (hex ?? "#2563eb").replacingOccurrences(of: "#", with: "")
        guard let value = Int(clean, radix: 16), clean.count == 6 else { return .blue }
        return Color(red: Double((value >> 16) & 255) / 255, green: Double((value >> 8) & 255) / 255, blue: Double(value & 255) / 255)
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
    @State private var showingEditor = false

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
        .toolbar { if participant != nil { Button("Изменить") { showingEditor = true } } }
        .sheet(isPresented: $showingEditor) { if let participant { ParticipantEditorView(event: event, participant: participant) } }
    }

    private func request(_ status: String) { pendingStatus = status; showConfirmation = true }
    private func statusTitle(_ status: String) -> String {
        ["ON_COURSE":"Запустить", "REGISTERED":"Вернуть в заявленные", "DNF":"Установить DNF", "DSQ":"Установить DSQ", "BLOCKED":"Заблокировать"][status] ?? status
    }
}

struct ParticipantEditorView: View {
    @EnvironmentObject private var store: OrganizerStore
    @Environment(\.dismiss) private var dismiss
    let event: OrganizerEvent
    let participantId: String
    @State private var bib: String
    @State private var lastName: String
    @State private var firstName: String
    @State private var middleName: String
    @State private var group: String
    @State private var organization: String
    @State private var courseId: String
    @State private var birthYear: String
    @State private var gender: String
    @State private var chip: String
    @State private var qualification: String

    init(event: OrganizerEvent, participant: LiveParticipant?) {
        self.event = event
        participantId = participant?.participantId ?? ""
        _bib = State(initialValue: participant?.bibNumber.map(String.init) ?? "")
        _lastName = State(initialValue: participant?.lastName ?? "")
        _firstName = State(initialValue: participant?.firstName ?? "")
        _middleName = State(initialValue: participant?.middleName ?? "")
        _group = State(initialValue: participant?.groupName ?? "")
        _organization = State(initialValue: participant?.organization ?? "")
        _courseId = State(initialValue: participant?.courseId ?? "")
        _birthYear = State(initialValue: participant?.birthYear ?? "")
        _gender = State(initialValue: participant?.gender ?? "")
        _chip = State(initialValue: participant?.chipNumber ?? "")
        _qualification = State(initialValue: participant?.qualification ?? "")
    }

    private var isValid: Bool {
        !lastName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&
        !firstName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&
        (bib.isEmpty || (Int(bib) ?? 0) > 0)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Участник") {
                    TextField("Стартовый номер (автоматически)", text: $bib).keyboardType(.numberPad)
                    TextField("Фамилия", text: $lastName).textContentType(.familyName)
                    TextField("Имя", text: $firstName).textContentType(.givenName)
                    TextField("Отчество", text: $middleName)
                    TextField("Год рождения", text: $birthYear).keyboardType(.numberPad)
                    Picker("Пол", selection: $gender) {
                        Text("Не указан").tag("")
                        Text("Мужской").tag("M")
                        Text("Женский").tag("F")
                    }
                }
                Section("Заявка") {
                    TextField("Группа", text: $group)
                    TextField("Команда или организация", text: $organization)
                    Picker("Дистанция", selection: $courseId) {
                        Text("Не назначена").tag("")
                        ForEach(store.courses) { Text($0.courseName).tag($0.courseId) }
                    }
                    TextField("Квалификация", text: $qualification)
                    TextField("Номер чипа", text: $chip).keyboardType(.numberPad)
                }
                if !store.errorMessage.isEmpty { Section { Label(store.errorMessage, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red) } }
            }
            .navigationTitle(participantId.isEmpty ? "Новый участник" : "Редактирование")
            .navigationBarTitleDisplayMode(.inline)
            .interactiveDismissDisabled(store.isLoading)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Отмена") { dismiss() }.disabled(store.isLoading) }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Сохранить") { Task {
                        let ok = await store.saveParticipant(
                            event: event, participantId: participantId, bib: bib,
                            lastName: lastName.trimmingCharacters(in: .whitespacesAndNewlines),
                            firstName: firstName.trimmingCharacters(in: .whitespacesAndNewlines),
                            middleName: middleName.trimmingCharacters(in: .whitespacesAndNewlines),
                            group: group.trimmingCharacters(in: .whitespacesAndNewlines),
                            organization: organization.trimmingCharacters(in: .whitespacesAndNewlines),
                            courseId: courseId, birthYear: birthYear, gender: gender,
                            chip: chip.trimmingCharacters(in: .whitespacesAndNewlines),
                            qualification: qualification.trimmingCharacters(in: .whitespacesAndNewlines)
                        )
                        if ok { dismiss() }
                    } }.disabled(!isValid || store.isLoading)
                }
            }
            .overlay { if store.isLoading { ProgressView().controlSize(.large) } }
        }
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
