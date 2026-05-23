import SwiftUI
import CoreLocation
import AVFoundation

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
}

struct TrackPoint: Codable, Identifiable {
    var id: String
    var timestamp_device: String
    var lat: Double
    var lon: Double
    var accuracy_m: Double
}

final class Store: ObservableObject {
    @Published var state = AppState()
    @Published var points: [TrackPoint] = []
    @Published var message = ""
    private let stateKey = "ios_native_state_v1"
    private let pointsKey = "ios_native_points_v1"
    init() { load() }
    func load() {
        if let data = UserDefaults.standard.data(forKey: stateKey), let s = try? JSONDecoder().decode(AppState.self, from: data) { state = s }
        if let data = UserDefaults.standard.data(forKey: pointsKey), let p = try? JSONDecoder().decode([TrackPoint].self, from: data) { points = p }
    }
    func save() {
        if let data = try? JSONEncoder().encode(state) { UserDefaults.standard.set(data, forKey: stateKey) }
        if let data = try? JSONEncoder().encode(points) { UserDefaults.standard.set(data, forKey: pointsKey) }
    }
    func reset() { state = AppState(serverURL: state.serverURL); points = []; save() }
}

final class ApiClient {
    static func post(url: URL, json: [String: Any]) async throws -> [String: Any] {
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: json)
        let (data, _) = try await URLSession.shared.data(for: request)
        return (try JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }
    static func get(url: URL) async throws -> [String: Any] {
        let (data, _) = try await URLSession.shared.data(from: url)
        return (try JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }
}

final class LocationRecorder: NSObject, ObservableObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var store: Store?
    private var lastSaved = Date.distantPast
    @Published var isRecording = false
    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyBestForNavigation
        manager.distanceFilter = 1
        manager.allowsBackgroundLocationUpdates = true
        manager.pausesLocationUpdatesAutomatically = false
        manager.showsBackgroundLocationIndicator = true
    }
    func attach(_ store: Store) { self.store = store }
    func requestPermissions() { manager.requestAlwaysAuthorization() }
    func start() {
        isRecording = true
        manager.startUpdatingLocation()
    }
    func stop() {
        isRecording = false
        manager.stopUpdatingLocation()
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
            if (obj["ok"] as? Bool) == true { await MainActor.run { store.points.removeAll(); store.save() } }
        } catch { }
    }
}

struct NativeContentView: View {
    @StateObject private var store = Store()
    @StateObject private var recorder = LocationRecorder()
    @State private var showQR = false
    @State private var bib = ""
    @State private var last = ""
    @State private var first = ""
    var body: some View {
        NavigationView {
            Form {
                Section("Сервер и событие") {
                    TextField("Сервер", text: $store.state.serverURL)
                    TextField("event_id", text: $store.state.eventId)
                    TextField("event_token", text: $store.state.eventToken)
                    Button("Сканировать QR подключения") { showQR = true }
                }
                Section("Участник") {
                    if store.state.participantId.isEmpty {
                        TextField("Номер", text: $bib).keyboardType(.numberPad)
                        Button("Найти по номеру") { Task { await findBib() } }
                        TextField("Фамилия", text: $last)
                        TextField("Имя", text: $first)
                        Button("Саморегистрация") { Task { await selfRegister() } }
                    } else {
                        Text("№ \(store.state.bibNumber) — \(store.state.fullName)")
                        Text("Статус: \(store.state.status)")
                    }
                }
                Section("Дистанция и GPS") {
                    Button("Разрешить геолокацию всегда") { recorder.requestPermissions() }
                    Button("Старт") { startCourse() }.disabled(store.state.participantId.isEmpty)
                    Button("Финиш / остановить GPS") { finishCourse() }
                    Text("Фоновая запись: \(recorder.isRecording ? "активна" : "остановлена")")
                    Text("Локальных GPS-точек: \(store.points.count)")
                    Button("Отправить трек сейчас") { Task { await recorder.sync(store: store) } }
                }
                Section { Button("Сбросить подключение", role: .destructive) { recorder.stop(); store.reset() } }
                if !store.message.isEmpty { Section("Сообщение") { Text(store.message) } }
            }
            .navigationTitle("Мобильная отметка")
            .sheet(isPresented: $showQR) { QRScannerView { text in showQR=false; applyQR(text) } }
            .onAppear { recorder.attach(store) }
            .onDisappear { store.save() }
        }
    }
    func apiBase() -> String { store.state.serverURL.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/api/events/" + store.state.eventId }
    func findBib() async {
        guard let url = URL(string: apiBase() + "/participants/by-bib/" + bib + "?token=" + store.state.eventToken) else { return }
        do { let obj = try await ApiClient.get(url: url); await applyParticipantResponse(obj) } catch { await MainActor.run { store.message = error.localizedDescription } }
    }
    func selfRegister() async {
        guard let url = URL(string: apiBase() + "/participants/register") else { return }
        do { let obj = try await ApiClient.post(url: url, json: ["event_token": store.state.eventToken, "last_name": last, "first_name": first, "registration_type": "SELF_REGISTERED", "device_id": UIDevice.current.identifierForVendor?.uuidString ?? UUID().uuidString]); await applyParticipantResponse(obj) } catch { await MainActor.run { store.message = error.localizedDescription } }
    }
    @MainActor func applyParticipantResponse(_ obj: [String: Any]) {
        let p = (obj["participant"] as? [String: Any]) ?? [:]
        if let id = p["participant_id"] as? String { store.state.participantId = id }
        store.state.bibNumber = p["bib_number"] as? Int ?? Int(String(describing: p["bib_number"] ?? "")) ?? 0
        store.state.fullName = [p["last_name"], p["first_name"], p["middle_name"]].compactMap { $0 as? String }.joined(separator: " ")
        store.message = store.state.participantId.isEmpty ? "Участник не найден" : "Участник подключён"
        store.save()
    }
    func startCourse() { store.state.status = "ON_COURSE"; store.state.actualStartTime = ISO8601DateFormatter().string(from: Date()); store.save(); recorder.start() }
    func finishCourse() { store.state.status = "FINISHED"; store.state.finishTime = ISO8601DateFormatter().string(from: Date()); store.save(); recorder.stop(); Task { await recorder.sync(store: store) } }
    func applyQR(_ text: String) {
        if let data = text.data(using: .utf8), let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            store.state.serverURL = obj["server_url"] as? String ?? store.state.serverURL
            store.state.eventId = obj["event_id"] as? String ?? store.state.eventId
            store.state.eventToken = obj["event_token"] as? String ?? store.state.eventToken
            store.state.eventName = obj["event_name"] as? String ?? ""
            store.save()
        }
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
