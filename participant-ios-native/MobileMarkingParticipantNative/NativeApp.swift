import SwiftUI
import CoreLocation
import AVFoundation
import Network

struct AppState: Codable {
    var serverURL: String = "https://marks.24virtual-tour.ru"
    var eventId: String = ""
    var eventToken: String = ""
    var eventName: String = ""
    var participantId: String = ""
    var bibNumber: Int = 0
    var fullName: String = ""
    var status: String = "REGISTERED"
    var actualStartTime: String = ""
    var finishTime: String = ""
    var finishCpId: String = "FINISH"
    var courseId: String?
    var courseName: String?
    var courseType: String?
    var choiceMode: String?
    var targetControlCount: Int?
    var maxCourseTimeSec: Int?
    var defaultControlScore: Int?
    var latePenaltyPerStartedMinute: Int?
    var courseControlScores: [String: Int]?
}

struct TrackPoint: Codable, Identifiable {
    var id: String
    var timestamp_device: String
    var lat: Double
    var lon: Double
    var accuracy_m: Double
}

struct CourseMark: Codable, Identifiable {
    var id: String
    var cpId: String
    var timestampDevice: String
    var rawJSON: String
}

struct MarkHistoryItem: Codable, Identifiable {
    var id: String
    var cpId: String
    var timestampDevice: String
    var isSynced: Bool
}

final class Store: ObservableObject {
    @Published var state = AppState()
    @Published var points: [TrackPoint] = []
    @Published var marks: [CourseMark] = []
    @Published var markHistory: [MarkHistoryItem] = []
    @Published var lastSyncDate: Date?
    @Published var message = ""
    private let stateKey = "ios_native_state_v1"
    private let pointsKey = "ios_native_points_v1"
    private let marksKey = "ios_native_marks_v1"
    private let historyKey = "ios_native_mark_history_v1"
    private let lastSyncKey = "ios_native_last_sync_v1"
    init() { load() }
    func load() {
        if let data = UserDefaults.standard.data(forKey: stateKey), let s = try? JSONDecoder().decode(AppState.self, from: data) {
            state = s
            if state.serverURL == "http://127.0.0.1:8080" || state.serverURL == "http://localhost:8080" {
                state.serverURL = "https://marks.24virtual-tour.ru"
                save()
            }
        }
        if let data = UserDefaults.standard.data(forKey: pointsKey), let p = try? JSONDecoder().decode([TrackPoint].self, from: data) { points = p }
        if let data = UserDefaults.standard.data(forKey: marksKey), let m = try? JSONDecoder().decode([CourseMark].self, from: data) { marks = m }
        if let data = UserDefaults.standard.data(forKey: historyKey), let h = try? JSONDecoder().decode([MarkHistoryItem].self, from: data) { markHistory = h }
        lastSyncDate = UserDefaults.standard.object(forKey: lastSyncKey) as? Date
    }
    func save() {
        if let data = try? JSONEncoder().encode(state) { UserDefaults.standard.set(data, forKey: stateKey) }
        if let data = try? JSONEncoder().encode(points) { UserDefaults.standard.set(data, forKey: pointsKey) }
        if let data = try? JSONEncoder().encode(marks) { UserDefaults.standard.set(data, forKey: marksKey) }
        if let data = try? JSONEncoder().encode(markHistory) { UserDefaults.standard.set(data, forKey: historyKey) }
        if let lastSyncDate { UserDefaults.standard.set(lastSyncDate, forKey: lastSyncKey) }
    }
    func reset() { state = AppState(serverURL: state.serverURL); points = []; marks = []; markHistory = []; lastSyncDate = nil; UserDefaults.standard.removeObject(forKey: lastSyncKey); save() }
}

final class ConnectivityMonitor: ObservableObject {
    @Published var isOnline = true
    private let monitor = NWPathMonitor()
    private let queue = DispatchQueue(label: "participant.connectivity")
    init() {
        monitor.pathUpdateHandler = { [weak self] path in
            DispatchQueue.main.async { self?.isOnline = path.status == .satisfied }
        }
        monitor.start(queue: queue)
    }
    deinit { monitor.cancel() }
}

final class ApiClient {
    static func post(url: URL, json: [String: Any]) async throws -> [String: Any] {
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: json)
        let (data, response) = try await URLSession.shared.data(for: request)
        return try decode(data: data, response: response)
    }
    static func get(url: URL) async throws -> [String: Any] {
        let (data, response) = try await URLSession.shared.data(from: url)
        return try decode(data: data, response: response)
    }
    private static func decode(data: Data, response: URLResponse) throws -> [String: Any] {
        let object = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            let text = object["error"] as? String ?? object["message"] as? String ?? "Ошибка сервера (\(http.statusCode))"
            throw NSError(domain: "MobileMarking", code: http.statusCode, userInfo: [NSLocalizedDescriptionKey: text])
        }
        return object
    }
}

final class LocationRecorder: NSObject, ObservableObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var store: Store?
    private var lastSaved = Date.distantPast
    @Published var isRecording = false
    @Published var authorizationStatus: CLAuthorizationStatus = .notDetermined
    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyBestForNavigation
        manager.distanceFilter = 1
        manager.allowsBackgroundLocationUpdates = true
        manager.pausesLocationUpdatesAutomatically = false
        manager.showsBackgroundLocationIndicator = true
        authorizationStatus = manager.authorizationStatus
    }
    func attach(_ store: Store) { self.store = store }
    func requestPermissions() {
        if manager.authorizationStatus == .notDetermined { manager.requestWhenInUseAuthorization() }
        else if manager.authorizationStatus == .authorizedWhenInUse { manager.requestAlwaysAuthorization() }
    }
    func start() {
        isRecording = true
        manager.startUpdatingLocation()
    }
    func stop() {
        isRecording = false
        manager.stopUpdatingLocation()
    }
    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        DispatchQueue.main.async { self.authorizationStatus = manager.authorizationStatus }
        if manager.authorizationStatus == .authorizedWhenInUse { manager.requestAlwaysAuthorization() }
    }
    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard isRecording, let loc = locations.last, let store = store else { return }
        guard Date().timeIntervalSince(lastSaved) >= 15 else { return }
        lastSaved = Date()
        let p = TrackPoint(id: UUID().uuidString, timestamp_device: ISO8601DateFormatter().string(from: Date()), lat: loc.coordinate.latitude, lon: loc.coordinate.longitude, accuracy_m: loc.horizontalAccuracy)
        store.points.append(p)
        store.save()
        Task { await sync(store: store) }
    }
    func sync(store: Store) async {
        guard !store.points.isEmpty, !store.state.eventId.isEmpty else { return }
        let base = store.state.serverURL.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: "\(base)/api/events/\(store.state.eventId)/tracks/bulk") else { return }
        let arr = store.points.map { ["track_point_id": $0.id, "event_id": store.state.eventId, "participant_id": store.state.participantId, "bib_number": store.state.bibNumber, "timestamp_device": $0.timestamp_device, "lat": $0.lat, "lon": $0.lon, "accuracy_m": $0.accuracy_m, "time_source": "IOS_NATIVE", "raw_json": "{}"] as [String: Any] }
        do {
            let obj = try await ApiClient.post(url: url, json: ["event_token": store.state.eventToken, "track_points": arr])
            if (obj["ok"] as? Bool) == true { await MainActor.run { store.points.removeAll(); store.lastSyncDate = Date(); store.save() } }
        } catch { }
    }
}

struct NativeContentView: View {
    @StateObject private var store = Store()
    @StateObject private var recorder = LocationRecorder()
    @StateObject private var connectivity = ConnectivityMonitor()
    @Environment(\.scenePhase) private var scenePhase
    @State private var showQR = false
    @State private var bib = ""
    @State private var last = ""
    @State private var first = ""
    @State private var working = false
    @State private var showManual = false
    @State private var confirmFinish = false
    @State private var scannerMode: ScannerMode = .event

    enum ScannerMode { case event, controlPoint }

    private var connected: Bool { !store.state.eventId.isEmpty && !store.state.eventToken.isEmpty }
    private var participantReady: Bool { !store.state.participantId.isEmpty }
    private var onCourse: Bool { store.state.status == "ON_COURSE" }
    private var finished: Bool { store.state.status == "FINISHED" }
    private var isChoiceCourse: Bool { store.state.courseType == "CHOICE" }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    statusHeader
                    if !connected { connectionCard }
                    else if !participantReady { participantCard }
                    else { courseCard }
                    if !store.message.isEmpty { messageBanner }
                    Menu {
                        if participantReady { Button("Синхронизировать сейчас") { Task { await syncAll() } } }
                        Button("Сбросить подключение", role: .destructive) { recorder.stop(); store.reset(); bib = ""; last = ""; first = "" }
                    } label: { Label("Помощь и настройки", systemImage: "ellipsis.circle") }
                        .font(.subheadline).padding(.vertical, 8)
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .navigationTitle("Участник").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $showQR) { QRScannerView { text in showQR = false; handleScannedCode(text) } }
            .confirmationDialog("Завершить дистанцию?", isPresented: $confirmFinish, titleVisibility: .visible) {
                Button("Финишировать", role: .destructive) { finishCourse() }
                Button("Отмена", role: .cancel) {}
            } message: { Text("GPS-запись будет остановлена, оставшиеся точки отправятся на сервер.") }
            .onAppear {
                recorder.attach(store)
                if onCourse { recorder.start() }
                if participantReady { Task { await syncAll() } }
            }
            .onChange(of: connectivity.isOnline) { online in
                if online && participantReady { Task { await syncAll() } }
            }
            .onChange(of: scenePhase) { phase in
                if phase == .active {
                    if onCourse { recorder.start() }
                    if participantReady { Task { await syncAll() } }
                }
            }
            .onDisappear { store.save() }
        }
    }

    private var statusHeader: some View {
        VStack(spacing: 8) {
            Image(systemName: finished ? "checkmark.circle.fill" : onCourse ? "location.fill" : "figure.run.circle.fill")
                .font(.system(size: 48)).foregroundStyle(finished ? .green : .blue)
            Text(finished ? "Дистанция завершена" : onCourse ? "Вы на дистанции" : connected ? (store.state.eventName.isEmpty ? "Событие подключено" : store.state.eventName) : "Готовы к старту?")
                .font(.title2.bold()).multilineTextAlignment(.center)
            Text(finished ? "Ваш трек сохранён" : onCourse ? "GPS-трек записывается автоматически" : connected ? "Найдите себя по стартовому номеру" : "Отсканируйте QR-код организатора")
                .font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }.frame(maxWidth: .infinity).padding(.vertical, 12)
    }

    private var connectionCard: some View {
        card {
            Label("Подключение", systemImage: "qrcode.viewfinder").font(.headline)
            Text("QR-код выдаёт организатор соревнования.").font(.subheadline).foregroundStyle(.secondary)
            primaryButton("Сканировать QR-код", icon: "qrcode.viewfinder") { scannerMode = .event; showQR = true }
            DisclosureGroup("Ввести данные вручную", isExpanded: $showManual) {
                VStack(spacing: 12) {
                    TextField("Адрес сервера", text: $store.state.serverURL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    TextField("ID события", text: $store.state.eventId).textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("Код подключения", text: $store.state.eventToken)
                }.textFieldStyle(.roundedBorder).padding(.top, 8)
            }.font(.subheadline)
        }
    }

    private var participantCard: some View {
        card {
            Label("Найдите себя", systemImage: "person.crop.circle.badge.checkmark").font(.headline)
            TextField("Стартовый номер", text: $bib).keyboardType(.numberPad)
                .font(.title3).padding(12).background(Color(.secondarySystemBackground)).clipShape(RoundedRectangle(cornerRadius: 12))
            primaryButton(working ? "Ищем…" : "Продолжить", icon: "arrow.right") { Task { await findBib() } }
                .disabled(working || bib.trimmingCharacters(in: .whitespaces).isEmpty)
            Divider()
            Text("Нет стартового номера?").font(.subheadline.bold())
            HStack { TextField("Фамилия", text: $last); TextField("Имя", text: $first) }.textFieldStyle(.roundedBorder)
            Button("Зарегистрироваться") { Task { await selfRegister() } }.buttonStyle(.bordered)
                .disabled(working || last.isEmpty || first.isEmpty)
        }
    }

    private var courseCard: some View {
        card {
            HStack {
                VStack(alignment: .leading, spacing: 4) { Text("№ \(store.state.bibNumber)").font(.title.bold()); Text(store.state.fullName).font(.headline) }
                Spacer(); Image(systemName: "person.fill.checkmark").font(.title).foregroundStyle(.green)
            }
            Divider()
            if let courseName = store.state.courseName, !courseName.isEmpty {
                Label(courseName, systemImage: "map").font(.headline)
            }
            if isChoiceCourse { choiceCourseStatus }
            if finished {
                Label("Финиш записан", systemImage: "flag.checkered").foregroundStyle(.green).font(.headline)
                syncStatus
                history
            } else if onCourse {
                HStack { Label(recorder.isRecording ? "GPS записывается" : "GPS ожидает разрешения", systemImage: "location.fill").foregroundStyle(recorder.isRecording ? .green : .orange); Spacer() }.font(.subheadline)
                syncStatus
                primaryButton("Отметить контрольный пункт", icon: "qrcode.viewfinder") { scannerMode = .controlPoint; showQR = true }
                history
                Button("Завершить вручную") { confirmFinish = true }.font(.footnote).foregroundStyle(.secondary).frame(maxWidth: .infinity)
            } else {
                Text("Разрешите геопозицию, чтобы трек записывался даже с погашенным экраном.").font(.subheadline).foregroundStyle(.secondary)
                Button { recorder.requestPermissions() } label: { Label(locationPermissionText, systemImage: "location.circle") }.buttonStyle(.bordered)
                primaryButton("Начать дистанцию", icon: "play.fill") { startCourse() }
            }
        }
    }

    private var choiceCourseStatus: some View {
        let unique = Set(store.markHistory.map(\.cpId)).subtracting([store.state.finishCpId])
        let scores = store.state.courseControlScores ?? [:]
        let fallback = store.state.defaultControlScore ?? 1
        let rawScore = unique.reduce(0) { $0 + (scores[$1] ?? fallback) }
        let required = store.state.choiceMode == "ALL_CONTROLS" ? scores.count : (store.state.targetControlCount ?? 0)
        let task = store.state.choiceMode == "ALL_CONTROLS" ? "Соберите все КП в любом порядке" : "Соберите \(required) КП за наименьшее время"
        let start = ISO8601DateFormatter().date(from: store.state.actualStartTime)
        let end = ISO8601DateFormatter().date(from: store.state.finishTime) ?? Date()
        let elapsed = start.map { max(0, Int(end.timeIntervalSince($0))) }
        let lateSeconds = max(0, (elapsed ?? 0) - (store.state.maxCourseTimeSec ?? Int.max))
        let lateMinutes = lateSeconds > 0 ? (lateSeconds + 59) / 60 : 0
        let penaltyPoints = lateMinutes * (store.state.latePenaltyPerStartedMinute ?? 0)
        return VStack(alignment: .leading, spacing: 8) {
            Label("Дистанция по выбору", systemImage: "point.3.connected.trianglepath.dotted").font(.headline).foregroundStyle(.blue)
            Text(task).font(.subheadline)
            HStack {
                Label("КП: \(unique.count)\(required > 0 ? "/\(required)" : "")", systemImage: "mappin.and.ellipse")
                Spacer()
                Label("\(rawScore) балл.", systemImage: "star.fill")
            }.font(.subheadline.bold())
            if let penalty = store.state.latePenaltyPerStartedMinute, penalty > 0 {
                Text("После контрольного времени: −\(penalty) балл. за каждую начатую минуту.").font(.caption).foregroundStyle(.orange)
                if lateMinutes > 0 { Text("Опоздание: \(lateMinutes) мин · штраф −\(penaltyPoints) · итог \(rawScore - penaltyPoints) балл.").font(.subheadline.bold()).foregroundStyle(.red) }
            }
        }.padding(12).background(Color.blue.opacity(0.07)).clipShape(RoundedRectangle(cornerRadius: 14))
    }

    private var syncStatus: some View {
        let pending = store.points.count + store.marks.count
        return HStack(spacing: 8) {
            Image(systemName: !connectivity.isOnline ? "wifi.slash" : pending == 0 ? "checkmark.icloud.fill" : "icloud.and.arrow.up")
            Text(!connectivity.isOnline ? "Нет сети · сохранено на телефоне: \(pending)" : pending == 0 ? "Все данные отправлены" : "Ожидают отправки: \(pending)")
        }.font(.subheadline).foregroundStyle(!connectivity.isOnline ? .orange : pending == 0 ? .green : .blue)
    }

    private var history: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !store.markHistory.isEmpty { Text("История отметок").font(.subheadline.bold()) }
            ForEach(store.markHistory.suffix(8)) { item in
                HStack {
                    Image(systemName: item.isSynced ? "checkmark.circle.fill" : "clock.fill").foregroundStyle(item.isSynced ? .green : .orange)
                    Text("КП \(item.cpId)")
                    Spacer()
                    Text(timeOnly(item.timestampDevice)).foregroundStyle(.secondary)
                }.font(.subheadline)
            }
        }
    }

    private var locationPermissionText: String {
        switch recorder.authorizationStatus {
        case .authorizedAlways: return "Геопозиция разрешена"
        case .authorizedWhenInUse: return "Разрешить геопозицию всегда"
        case .denied, .restricted: return "Геопозиция запрещена в настройках"
        default: return "Разрешить геопозицию"
        }
    }

    private var messageBanner: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "info.circle.fill").foregroundStyle(.blue); Text(store.message).font(.subheadline); Spacer()
            Button { store.message = "" } label: { Image(systemName: "xmark") }.foregroundStyle(.secondary)
        }.padding(14).background(Color.blue.opacity(0.09)).clipShape(RoundedRectangle(cornerRadius: 14))
    }

    private func card<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 14, content: content).padding(18).frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(.systemBackground)).clipShape(RoundedRectangle(cornerRadius: 20)).shadow(color: .black.opacity(0.05), radius: 12, y: 4)
    }
    private func primaryButton(_ title: String, icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) { Label(title, systemImage: icon).font(.headline).frame(maxWidth: .infinity).padding(.vertical, 12) }.buttonStyle(.borderedProminent).controlSize(.large)
    }

    func apiBase() -> String { store.state.serverURL.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/api/events/" + store.state.eventId }
    func findBib() async {
        let cleanBib = bib.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let token = store.state.eventToken.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed), let url = URL(string: apiBase() + "/participants/by-bib/" + cleanBib + "?token=" + token) else { return }
        await MainActor.run { working = true; store.message = "" }
        do { let obj = try await ApiClient.get(url: url); applyParticipantResponse(obj) } catch { await MainActor.run { store.message = readable(error); working = false } }
    }
    func selfRegister() async {
        guard let url = URL(string: apiBase() + "/participants/register") else { return }
        await MainActor.run { working = true; store.message = "" }
        do { let obj = try await ApiClient.post(url: url, json: ["event_token": store.state.eventToken, "last_name": last, "first_name": first, "registration_type": "SELF_REGISTERED", "device_id": UIDevice.current.identifierForVendor?.uuidString ?? UUID().uuidString]); applyParticipantResponse(obj) } catch { await MainActor.run { store.message = readable(error); working = false } }
    }
    @MainActor func applyParticipantResponse(_ obj: [String: Any]) {
        let p = (obj["participant"] as? [String: Any]) ?? [:]
        let event = (obj["event"] as? [String: Any]) ?? [:]
        let course = (obj["course"] as? [String: Any]) ?? [:]
        let controls = (obj["course_controls"] as? [[String: Any]]) ?? []
        if let id = p["participant_id"] as? String { store.state.participantId = id }
        store.state.bibNumber = p["bib_number"] as? Int ?? Int(String(describing: p["bib_number"] ?? "")) ?? 0
        store.state.fullName = [p["last_name"], p["first_name"], p["middle_name"]].compactMap { $0 as? String }.joined(separator: " ")
        store.state.courseId = p["course_id"] as? String
        store.state.courseName = course["course_name"] as? String
        store.state.courseType = course["course_type"] as? String ?? "ORDERED"
        store.state.choiceMode = course["choice_mode"] as? String
        store.state.targetControlCount = intValue(course["target_control_count"])
        store.state.maxCourseTimeSec = intValue(course["max_course_time_sec"])
        store.state.defaultControlScore = intValue(course["default_control_score"]) ?? 1
        store.state.latePenaltyPerStartedMinute = intValue(course["late_penalty_per_started_minute"]) ?? 0
        store.state.courseControlScores = Dictionary(uniqueKeysWithValues: controls.compactMap { control in
            guard intValue(control["is_finish"]) != 1, let cp = control["cp_id"] as? String else { return nil }
            return (cp, intValue(control["score_points"]) ?? store.state.defaultControlScore ?? 1)
        })
        store.state.finishCpId = course["finish_cp_id"] as? String ?? event["finish_cp_id"] as? String ?? "FINISH"
        store.message = store.state.participantId.isEmpty ? "Участник не найден. Проверьте номер." : "Участник подключён. Всё готово к старту."
        working = false
        store.save()
    }
    func startCourse() {
        guard recorder.authorizationStatus == .authorizedAlways || recorder.authorizationStatus == .authorizedWhenInUse else {
            store.message = "Сначала разрешите геопозицию. Без неё трек дистанции не запишется."
            recorder.requestPermissions()
            return
        }
        store.state.status = "ON_COURSE"; store.state.actualStartTime = ISO8601DateFormatter().string(from: Date()); store.message = "Старт записан. GPS-трек сохраняется автоматически."; store.save(); recorder.start()
    }
    func finishCourse() { store.state.status = "FINISHED"; store.state.finishTime = ISO8601DateFormatter().string(from: Date()); store.message = "Финиш записан. Спасибо!"; store.save(); recorder.stop(); Task { await syncAll() } }
    func handleScannedCode(_ text: String) {
        scannerMode == .event ? applyQR(text) : applyControlPoint(text)
    }
    func applyControlPoint(_ text: String) {
        guard onCourse else { store.message = "Сначала начните дистанцию."; return }
        guard let data = text.data(using: .utf8), let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let cpId = object["cp_id"] as? String, !cpId.isEmpty else {
            store.message = "Это не QR-код контрольного пункта."
            return
        }
        if store.markHistory.contains(where: { $0.cpId == cpId }) { store.message = "КП \(cpId) уже отмечен. Повтор не сохранён."; return }
        let timestamp = ISO8601DateFormatter().string(from: Date())
        let id = UUID().uuidString
        store.marks.append(CourseMark(id: id, cpId: cpId, timestampDevice: timestamp, rawJSON: text))
        store.markHistory.append(MarkHistoryItem(id: id, cpId: cpId, timestampDevice: timestamp, isSynced: false))
        store.message = "КП \(cpId) отмечен."
        store.save()
        if cpId.caseInsensitiveCompare(store.state.finishCpId) == .orderedSame {
            finishCourse()
        } else {
            Task { await syncMarks() }
        }
    }
    func syncAll() async {
        await syncMarks()
        await recorder.sync(store: store)
    }
    func syncMarks() async {
        guard !store.marks.isEmpty, let url = URL(string: apiBase() + "/marks/bulk") else { return }
        let pending = store.marks
        let payload = pending.map { mark in
            ["mark_id": mark.id, "event_id": store.state.eventId, "participant_id": store.state.participantId, "bib_number": store.state.bibNumber, "cp_id": mark.cpId, "mark_type": "QR", "timestamp_device": mark.timestampDevice, "actual_start_time": store.state.actualStartTime, "time_source": "IOS_NATIVE", "device_id": UIDevice.current.identifierForVendor?.uuidString ?? "", "raw_tag_json": mark.rawJSON] as [String: Any]
        }
        do {
            let object = try await ApiClient.post(url: url, json: ["event_token": store.state.eventToken, "marks": payload])
            if (object["ok"] as? Bool) == true {
                let sent = Set(pending.map(\.id))
                await MainActor.run {
                    store.marks.removeAll { sent.contains($0.id) }
                    for index in store.markHistory.indices where sent.contains(store.markHistory[index].id) { store.markHistory[index].isSynced = true }
                    store.lastSyncDate = Date()
                    store.save()
                }
            }
        } catch { await MainActor.run { store.message = "Отметка сохранена на телефоне и отправится при появлении связи." } }
    }
    func applyQR(_ text: String) {
        if let data = text.data(using: .utf8), let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            store.state.serverURL = obj["server_url"] as? String ?? store.state.serverURL
            store.state.eventId = obj["event_id"] as? String ?? store.state.eventId
            store.state.eventToken = obj["event_token"] as? String ?? store.state.eventToken
            store.state.eventName = obj["event_name"] as? String ?? ""
            store.message = (store.state.eventId.isEmpty || store.state.eventToken.isEmpty) ? "QR-код не содержит данных события." : "Подключение выполнено."
            store.save()
        } else { store.message = "Не удалось прочитать QR-код подключения." }
    }
    func readable(_ error: Error) -> String {
        let text = error.localizedDescription
        if text.localizedCaseInsensitiveContains("not found") { return "Участник с таким номером не найден." }
        if text.localizedCaseInsensitiveContains("connect") || text.localizedCaseInsensitiveContains("offline") { return "Нет связи с сервером. Проверьте интернет и попробуйте снова." }
        return text
    }
    func intValue(_ value: Any?) -> Int? {
        if let number = value as? NSNumber { return number.intValue }
        if let string = value as? String { return Int(string) }
        return nil
    }
    func timeOnly(_ iso: String) -> String {
        guard let date = ISO8601DateFormatter().date(from: iso) else { return iso }
        return date.formatted(date: .omitted, time: .shortened)
    }
}

struct QRScannerView: UIViewControllerRepresentable {
    var onCode: (String) -> Void
    func makeUIViewController(context: Context) -> ScannerController { let vc = ScannerController(); vc.onCode = onCode; return vc }
    func updateUIViewController(_ uiViewController: ScannerController, context: Context) {}
}

final class ScannerController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    var onCode: ((String) -> Void)?
    private let session = AVCaptureSession()
    override func viewDidLoad() {
        super.viewDidLoad()
        guard let device = AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else { return }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        guard session.canAddOutput(output) else { return }
        session.addOutput(output)
        output.setMetadataObjectsDelegate(self, queue: .main)
        output.metadataObjectTypes = [.qr]
        let preview = AVCaptureVideoPreviewLayer(session: session)
        preview.frame = view.bounds; preview.videoGravity = .resizeAspectFill; view.layer.addSublayer(preview)
        session.startRunning()
    }
    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard let obj = metadataObjects.first as? AVMetadataMachineReadableCodeObject, let value = obj.stringValue else { return }
        session.stopRunning(); onCode?(value)
    }
}
