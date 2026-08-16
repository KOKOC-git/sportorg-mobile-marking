package ru.mobilemarking.participant;

import android.Manifest;
import android.app.Activity;
import android.app.PendingIntent;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.location.Location;
import android.location.LocationManager;
import android.location.LocationListener;
import android.nfc.NdefMessage;
import android.nfc.NdefRecord;
import android.nfc.NfcAdapter;
import android.net.Uri;
import android.nfc.Tag;
import android.nfc.tech.Ndef;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;


import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;

public class MainActivity extends Activity implements LocationListener {
    private SharedPreferences prefs;
    private LocalDb db;
    private NfcAdapter nfcAdapter;
    private String scanMode = "";
    private String pendingScanMode = "";
    private String pendingScanPrompt = "";
    private LinearLayout root;
    private Handler timerHandler;
    private Runnable timerRunnable;
    private TextView courseTimerView;
    private Location liveLocation;
    private long lastTrackSavedElapsedMs = 0;
    private static final long TRACK_MIN_INTERVAL_MS = 3000;
    private static final String STATUS_REGISTERED = "REGISTERED";
    private static final String STATUS_ON_COURSE = "ON_COURSE";
    private static final String STATUS_TIME_EXCEEDED = "TIME_EXCEEDED";
    private static final String STATUS_FINISHED = "FINISHED";
    private static final int QR_SCAN_REQUEST = 501;
    private static final String DEFAULT_SERVER_URL = "https://marks.24virtual-tour.ru";

    @Override protected void onCreate(Bundle savedInstanceState) { super.onCreate(savedInstanceState); setupSystemBars(); timerHandler = new Handler(Looper.getMainLooper()); prefs = getSharedPreferences("participant_state", MODE_PRIVATE); migrateDefaultServer(); db = new LocalDb(this); nfcAdapter = NfcAdapter.getDefaultAdapter(this); requestBasicPermissions(); if (!handleDeepLink(getIntent())) route(); }
    @Override protected void onResume() { super.onResume(); enableNfcForeground(); startLocationUpdates(); startTrackServiceIfNeeded(); if (courseTimerView != null) startCourseTimer(courseTimerView); }
    @Override protected void onPause() { super.onPause(); pauseCourseTimer(); stopLocationUpdates(); if (nfcAdapter != null) nfcAdapter.disableForegroundDispatch(this); }
    @Override protected void onNewIntent(Intent intent) { super.onNewIntent(intent); setIntent(intent); if (!handleDeepLink(intent)) handleNfcIntent(intent); }

    private void setupSystemBars() {
        try {
            getWindow().setStatusBarColor(Color.parseColor("#F5F7FB"));
            getWindow().setNavigationBarColor(Color.parseColor("#F5F7FB"));
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        } catch (Exception ignored) {}
    }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private int systemBarHeight(String name) {
        int id = getResources().getIdentifier(name, "dimen", "android");
        return id > 0 ? getResources().getDimensionPixelSize(id) : 0;
    }

    private void requestBasicPermissions() {
        try {
            ArrayList<String> perms = new ArrayList<>();
            if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED)
                perms.add(Manifest.permission.CAMERA);
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED)
                perms.add(Manifest.permission.ACCESS_FINE_LOCATION);
            if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED)
                perms.add(Manifest.permission.ACCESS_COARSE_LOCATION);
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                perms.add(Manifest.permission.POST_NOTIFICATIONS);
            if (!perms.isEmpty()) requestPermissions(perms.toArray(new String[0]), 10);
        } catch (Exception e) {
            toast("Проверьте разрешения приложения в настройках Android");
        }
    }
    private void enableNfcForeground() { if (nfcAdapter == null) return; Intent intent = new Intent(this, getClass()).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP); PendingIntent pendingIntent = PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_MUTABLE); nfcAdapter.enableForegroundDispatch(this, pendingIntent, null, null); }
    private boolean shouldRunTrackService() {
        String status = prefs.getString("status", "");
        return STATUS_ON_COURSE.equals(status) || STATUS_TIME_EXCEEDED.equals(status);
    }
    private void startTrackServiceIfNeeded() {
        try {
            if (!shouldRunTrackService()) return;
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED &&
                checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                toast("Для фоновой записи GPS разрешите геолокацию");
                return;
            }
            Intent i = new Intent(this, TrackRecorderService.class).setAction(TrackRecorderService.ACTION_START);
            if (Build.VERSION.SDK_INT >= 26) startForegroundService(i); else startService(i);
        } catch (Exception e) {
            toast("Фоновая запись GPS не запущена. Проверьте разрешения геолокации и уведомлений.");
        }
    }
    private void stopTrackService() {
        try {
            Intent i = new Intent(this, TrackRecorderService.class).setAction(TrackRecorderService.ACTION_STOP);
            startService(i);
        } catch (Exception ignored) {}
    }

    private boolean handleDeepLink(Intent intent) {
        try {
            if (intent == null || intent.getData() == null) return false;
            Uri uri = intent.getData();
            if (!"mobilemarking".equals(uri.getScheme()) || !"event".equals(uri.getHost())) return false;
            String server = uri.getQueryParameter("server_url");
            String eventId = uri.getQueryParameter("event_id");
            String token = uri.getQueryParameter("event_token");
            String eventName = uri.getQueryParameter("event_name");
            if (server == null || eventId == null || token == null || eventId.trim().isEmpty() || token.trim().isEmpty()) {
                toast("В ссылке нет данных соревнования");
                return true;
            }
            prefs.edit()
                    .putString("server_url", cleanUrl(server))
                    .putString("event_id", eventId.trim())
                    .putString("event_token", token.trim())
                    .putString("event_name", eventName == null || eventName.trim().isEmpty() ? eventId.trim() : eventName.trim())
                    .apply();
            fetchEventBundleThen(() -> runOnUiThread(this::showRegistrationScreen));
            toast("Соревнование подключается");
            return true;
        } catch (Exception e) {
            toast("Ошибка ссылки приложения: " + e.getMessage());
            return true;
        }
    }

    private void route() { String status = prefs.getString("status", ""); if (prefs.getString("event_id", "").isEmpty()) { showConnectScreen(); return; } if (prefs.getString("participant_id", "").isEmpty()) { showRegistrationScreen(); return; } if ((STATUS_ON_COURSE.equals(status) || STATUS_TIME_EXCEEDED.equals(status)) && !isFinishedOrTimeoutClosed()) { showMarkScreen(); return; } if (STATUS_FINISHED.equals(status)) { showFinishScreen(); return; } showParticipantHome(); }
    private boolean isFinishedOrTimeoutClosed() { if (!prefs.getString("finish_time", "").isEmpty()) return true; long startMs = getStartMillis(); int maxSec = prefs.getInt("max_course_time_sec", 7200); String behavior = prefs.getString("after_timeout_behavior", "ACCEPT_WITH_LATE_FLAG"); if (startMs > 0 && maxSec > 0 && (trustedNowMillis() - startMs) / 1000 > maxSec) { prefs.edit().putString("status", STATUS_TIME_EXCEEDED).apply(); startTrackServiceIfNeeded(); return "AUTO_DNF".equals(behavior); } return false; }
    private void base(String title) {
        clearCourseTimer();
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(Color.parseColor("#F5F7FB"));
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(18), systemBarHeight("status_bar_height") + dp(18), dp(18), systemBarHeight("navigation_bar_height") + dp(18));
        scroll.addView(root);
        TextView h = text("Участник", 18, true);
        h.setTextColor(Color.parseColor("#1B2A41"));
        h.setGravity(Gravity.CENTER_HORIZONTAL);
        root.addView(h);
        if (!"Участник".equals(title)) {
            TextView section = text(title, 13, false);
            section.setTextColor(Color.parseColor("#68758A"));
            section.setGravity(Gravity.CENTER_HORIZONTAL);
            root.addView(section);
        }
        spacer(10);
        setContentView(scroll);
    }

    private void statusHeader(String icon, String title, String subtitle, String color) {
        TextView symbol = text(icon, 42, false);
        symbol.setGravity(Gravity.CENTER_HORIZONTAL);
        symbol.setTextColor(Color.parseColor(color));
        root.addView(symbol);
        TextView heading = text(title, 22, true);
        heading.setGravity(Gravity.CENTER_HORIZONTAL);
        root.addView(heading);
        TextView detail = text(subtitle, 14, false);
        detail.setGravity(Gravity.CENTER_HORIZONTAL);
        detail.setTextColor(Color.parseColor("#68758A"));
        root.addView(detail);
        spacer(8);
    }
    private TextView text(String s, int sp, boolean bold) {
        TextView v = new TextView(this);
        v.setText(s);
        v.setTextSize(sp);
        v.setTextColor(Color.parseColor("#243447"));
        v.setLineSpacing(0f, 1.1f);
        v.setPadding(0, 8, 0, 8);
        if (bold) v.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        return v;
    }
    private void spacer(int dp) {
        View v = new View(this);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp * 2);
        v.setLayoutParams(lp);
        root.addView(v);
    }
    private LinearLayout card() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.WHITE);
        bg.setCornerRadius(dp(20));
        bg.setStroke(2, Color.parseColor("#DCE3EE"));
        box.setBackground(bg);
        box.setPadding(dp(18), dp(16), dp(18), dp(16));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, 20);
        box.setLayoutParams(lp);
        root.addView(box);
        return box;
    }
    private EditText input(String hint) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setSingleLine(true);
        e.setTextColor(Color.parseColor("#243447"));
        e.setHintTextColor(Color.parseColor("#7C8A9A"));
        e.setPadding(24, 22, 24, 22);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor("#F8FAFD"));
        bg.setCornerRadius(20f);
        bg.setStroke(2, Color.parseColor("#D5DFEA"));
        e.setBackground(bg);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, 16);
        e.setLayoutParams(lp);
        return e;
    }
    private Button btn(String label, View.OnClickListener listener) { return btn(label, listener, true); }
    private Button btn(String label, View.OnClickListener listener, boolean primary) {
        Button b = createButton(label, listener, primary);
        root.addView(b);
        return b;
    }
    private Button cardButton(LinearLayout parent, String label, View.OnClickListener listener, boolean primary) {
        Button b = createButton(label, listener, primary);
        parent.addView(b);
        return b;
    }
    private Button createButton(String label, View.OnClickListener listener, boolean primary) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setTextColor(primary ? Color.WHITE : Color.parseColor("#1565C0"));
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(14));
        bg.setColor(primary ? Color.parseColor("#1565C0") : Color.WHITE);
        bg.setStroke(primary ? 0 : 2, Color.parseColor("#1565C0"));
        b.setBackground(bg);
        b.setPadding(dp(16), dp(14), dp(16), dp(14));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, 16);
        b.setLayoutParams(lp);
        b.setOnClickListener(listener);
        return b;
    }

    private boolean hasCameraPermission() { return checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED; }
    private void startQrScan(String mode, String prompt) {
        scanMode = mode;
        if (!hasCameraPermission()) {
            pendingScanMode = mode;
            pendingScanPrompt = prompt;
            requestPermissions(new String[]{Manifest.permission.CAMERA}, 20);
            return;
        }
        try {
            Intent i = new Intent(this, QrScanActivity.class);
            i.putExtra("mode", mode);
            i.putExtra("prompt", prompt);
            startActivityForResult(i, QR_SCAN_REQUEST);
        } catch (Exception e) {
            toast("Не удалось открыть сканер QR. Можно ввести QR вручную. Ошибка: " + e.getMessage());
            showManualQrScreen(mode);
        }
    }
    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 20) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                String mode = pendingScanMode.isEmpty() ? scanMode : pendingScanMode;
                String prompt = pendingScanPrompt.isEmpty() ? "QR" : pendingScanPrompt;
                pendingScanMode = "";
                pendingScanPrompt = "";
                startQrScan(mode, prompt);
            } else {
                toast("Для сканирования QR нужно разрешение камеры");
            }
        }
    }

    private void showConnectScreen() {
        base("Подключение к соревнованию");
        statusHeader("⌁", "Готовы к старту?", "Отсканируйте QR-код организатора", "#2563EB");
        LinearLayout info = card();
        info.addView(text("Подключение", 18, true));
        info.addView(text("QR-код выдаёт организатор соревнования.", 14, false));
        cardButton(info, "Сканировать QR-код", v -> startQrScan("EVENT", "QR соревнования"), true);
        cardButton(info, "Ввести QR вручную", v -> showManualQrScreen("EVENT"), false);
        LinearLayout manual = card();
        manual.addView(text("Ручное подключение", 18, true));
        manual.addView(text("Используйте этот вариант, если камера временно недоступна.", 14, false));
        EditText server = input(DEFAULT_SERVER_URL);
        server.setText(prefs.getString("server_url", DEFAULT_SERVER_URL));
        EditText eventId = input("event_id");
        EditText token = input("event_token");
        manual.addView(server);
        manual.addView(eventId);
        manual.addView(token);
        cardButton(manual, "Сохранить подключение", v -> {
            prefs.edit().putString("server_url", cleanUrl(server.getText().toString())).putString("event_id", eventId.getText().toString().trim()).putString("event_token", token.getText().toString().trim()).putString("event_name", eventId.getText().toString().trim()).apply();
            fetchEventBundleThen(() -> runOnUiThread(this::showRegistrationScreen));
        }, true);
    }

    private void migrateDefaultServer() {
        String saved = prefs.getString("server_url", "");
        if (saved.isEmpty() || "http://127.0.0.1:8080".equals(saved) || "http://localhost:8080".equals(saved)) {
            prefs.edit().putString("server_url", DEFAULT_SERVER_URL).apply();
        }
    }
    private void showRegistrationScreen() {
        base("Регистрация участника");
        statusHeader("✓", prefs.getString("event_name", "Событие подключено"), "Найдите себя по стартовому номеру", "#2563EB");
        LinearLayout eventCard = card();
        eventCard.addView(text("Найдите себя", 18, true));
        EditText bib = input("Введите нагрудный номер");
        bib.setInputType(InputType.TYPE_CLASS_NUMBER);
        eventCard.addView(bib);
        cardButton(eventCard, "Продолжить", v -> findByBib(bib.getText().toString().trim()), true);
        eventCard.addView(text("Нет стартового номера?", 14, true));
        cardButton(eventCard, "Зарегистрироваться", v -> showSelfRegistrationScreen(), false);
        btn("Сменить соревнование", v -> { clearParticipantOnly(); clearEvent(); showConnectScreen(); }, false);
    }
    private void showSelfRegistrationScreen() {
        base("Саморегистрация");
        LinearLayout form = card();
        form.addView(text("Заполните данные участника", 18, true));
        EditText last = input("Фамилия");
        EditText first = input("Имя");
        EditText middle = input("Отчество");
        EditText birth = input("Дата рождения, например 2011-02-20");
        EditText gender = input("Пол: M/F");
        EditText group = input("Группа / команда, необязательно");
        form.addView(last); form.addView(first); form.addView(middle); form.addView(birth); form.addView(gender); form.addView(group);
        btn("Зарегистрироваться", v -> selfRegister(last.getText().toString(), first.getText().toString(), middle.getText().toString(), birth.getText().toString(), gender.getText().toString(), group.getText().toString()));
        btn("Назад", v -> showRegistrationScreen(), false);
    }
    private void showParticipantHome() {
        base("Профиль участника");
        statusHeader("●", prefs.getString("event_name", "Событие подключено"), "Проверьте данные и начинайте дистанцию", "#2563EB");
        LinearLayout head = card();
        head.addView(text(prefs.getString("event_name", ""), 20, true));
        head.addView(text("№ " + prefs.getInt("bib_number", 0) + "\n" + prefs.getString("full_name", ""), 18, false));
        head.addView(text("Дистанция: " + prefs.getString("course_id", ""), 15, false));
        String choiceRule = choiceCourseRuleText();
        if (!choiceRule.isEmpty()) head.addView(text(choiceRule, 15, true));
        head.addView(text(serverTimeStatusText(), 14, false));
        String startMode = prefs.getString("start_mode", "SELF_START");
        if ("PROTOCOL_START".equals(startMode)) {
            head.addView(text("Старт по протоколу: " + prefs.getString("planned_start_time", "не задан"), 15, true));
            cardButton(head, "Перейти к отметке КП", v -> startProtocolCourse(), true);
        } else {
            head.addView(text("Режим старта: самостарт", 15, false));
            cardButton(head, "Начать дистанцию", v -> selfStartCourse(), true);
        }
        btn("Синхронизировать", v -> syncMarks(), false);
        btn("Журнал отметок", v -> showJournal(), false);
        btn("Сменить участника / соревнование", v -> { clearParticipantOnly(); clearEvent(); showConnectScreen(); }, false);
    }
    private void showMarkScreen() {
        base("Отметка контрольных пунктов");
        statusHeader("⌖", "Вы на дистанции", "GPS-трек записывается автоматически", "#2563EB");
        LinearLayout statusCard = card();
        statusCard.addView(text(prefs.getString("event_name", ""), 19, true));
        statusCard.addView(text("№ " + prefs.getInt("bib_number", 0) + " — " + prefs.getString("full_name", ""), 16, false));
        String choiceRule = choiceCourseRuleText();
        if (!choiceRule.isEmpty()) statusCard.addView(text(choiceRule, 14, true));
        TextView timer = text(courseTimerText(), 17, true);
        statusCard.addView(timer);
        statusCard.addView(text(serverTimeStatusText(), 13, false));
        statusCard.addView(text("GPS-трек: фоновая запись активна. Неотправленных точек: " + db.unsyncedTrackCount(), 13, false));
        startCourseTimer(timer);
        String last = db.lastMarkSummary();
        if (!last.isEmpty()) statusCard.addView(text("Последняя отметка:\n" + last, 14, false));
        cardButton(statusCard, "Отметить контрольный пункт", v -> startQrScan("CP", "QR КП"), true);
        cardButton(statusCard, "Синхронизировать сейчас", v -> syncMarks(), false);
        cardButton(statusCard, "История отметок", v -> showJournal(), false);
        LinearLayout help = card();
        help.addView(text("Подсказка", 18, true));
        help.addView(text("GPS-трек пишется в фоне через уведомление. Экран можно заблокировать, но в настройках Android лучше разрешить приложению работу без ограничения батареи. Для NFC приложите телефон к метке КП, пока открыт экран отметки.", 14, false));
    }
    private void showFinishScreen() {
        base("Финиш");
        statusHeader("✓", "Дистанция завершена", "Ваш трек сохранён", "#16A34A");
        LinearLayout finish = card();
        finish.addView(text("Дистанция завершена", 20, true));
        finish.addView(text("Время финиша: " + prefs.getString("finish_time", ""), 16, false));
        finish.addView(text("Неотправленных отметок: " + db.unsyncedCount(), 16, false));
        cardButton(finish, "Синхронизировать", v -> syncMarks(), true);
        cardButton(finish, "История отметок", v -> showJournal(), false);
        btn("На главный экран", v -> showParticipantHome(), false);
    }
    private void showJournal() {
        base("Журнал отметок");
        LinearLayout journal = card();
        journal.addView(text(db.allMarksText(), 15, false));
        btn("Синхронизировать", v -> syncMarks());
        btn("Назад", v -> route(), false);
    }
    private void startProtocolCourse() { prefs.edit().putString("status", STATUS_ON_COURSE).apply(); startTrackServiceIfNeeded(); showMarkScreen(); }
    private void selfStartCourse() {
        String now = trustedIsoNow();
        prefs.edit().putString("actual_start_time", now).putString("status", STATUS_ON_COURSE).apply();
        startTrackServiceIfNeeded();
        showMarkScreen();
    }
    private long getStartMillis() { String s = prefs.getString("actual_start_time", ""); if (s.isEmpty()) s = prefs.getString("planned_start_time", ""); return parseIsoMillis(s); }
    private String courseTimerText() {
        long startMs = getStartMillis();
        long sec = startMs > 0 ? Math.max(0, (trustedNowMillis() - startMs) / 1000) : 0;
        int maxSec = prefs.getInt("max_course_time_sec", 7200);
        if (startMs > 0 && maxSec > 0 && sec > maxSec && STATUS_ON_COURSE.equals(prefs.getString("status", ""))) {
            prefs.edit().putString("status", STATUS_TIME_EXCEEDED).apply();
        }
        String prefix = STATUS_TIME_EXCEEDED.equals(prefs.getString("status", "")) ? "Контрольное время истекло • " : "На дистанции • ";
        return prefix + "Время: " + fmtDuration(sec);
    }
    private void startCourseTimer(TextView target) {
        if (timerHandler == null || target == null) return;
        pauseCourseTimer();
        courseTimerView = target;
        timerRunnable = new Runnable() {
            @Override public void run() {
                if (courseTimerView == null) return;
                courseTimerView.setText(courseTimerText());
                timerHandler.postDelayed(this, 1000);
            }
        };
        timerRunnable.run();
    }
    private void pauseCourseTimer() {
        if (timerHandler != null && timerRunnable != null) timerHandler.removeCallbacks(timerRunnable);
    }
    private void clearCourseTimer() {
        pauseCourseTimer();
        timerRunnable = null;
        courseTimerView = null;
    }
    private void findByBib(String bib) { if (bib.isEmpty()) { toast("Введите номер"); return; } String url = apiBase() + "/participants/by-bib/" + bib + "?token=" + enc(prefs.getString("event_token", "")); getJson(url, obj -> runOnUiThread(() -> { try { applyServerTimeFromResponse(obj); if (obj.optBoolean("found")) { saveParticipant(obj.getJSONObject("participant"), obj); toast("Участник найден"); showParticipantHome(); } else { toast("Участник не найден. Заполните саморегистрацию."); showSelfRegistrationScreen(); } } catch (Exception e) { toast(e.getMessage()); } })); }
    private void selfRegister(String last, String first, String middle, String birth, String gender, String group) { if (last.trim().isEmpty() || first.trim().isEmpty()) { toast("Введите фамилию и имя"); return; } try { JSONObject data = new JSONObject(); data.put("event_token", prefs.getString("event_token", "")); data.put("last_name", last.trim()); data.put("first_name", first.trim()); data.put("middle_name", middle.trim()); data.put("birth_date", birth.trim()); data.put("gender", gender.trim()); data.put("group_name", group.trim()); data.put("registration_type", "SELF_REGISTERED"); data.put("device_id", deviceId()); postJson(apiBase() + "/participants/register", data, obj -> runOnUiThread(() -> { try { applyServerTimeFromResponse(obj); saveParticipant(obj.getJSONObject("participant"), obj); toast("Регистрация выполнена. Номер: " + prefs.getInt("bib_number", 0)); showParticipantHome(); } catch (Exception e) { toast(e.getMessage()); } })); } catch (Exception e) { toast(e.getMessage()); } }
    private String choiceCourseRuleText() {
        if (!"CHOICE".equals(prefs.getString("course_type", "ORDERED"))) return "";
        String task = "ALL_CONTROLS".equals(prefs.getString("choice_mode", "TARGET_COUNT"))
                ? "Соберите все КП в любом порядке"
                : "Соберите " + prefs.getInt("target_control_count", 0) + " КП в любом порядке за наименьшее время";
        int penalty = prefs.getInt("late_penalty_per_started_minute", 0);
        return task + ". Баллы за КП учитываются сервером" + (penalty > 0 ? "; опоздание: −" + penalty + " за каждую начатую минуту" : "") + ".";
    }
    private void saveParticipant(JSONObject p, JSONObject bundle) throws Exception {
        String full = (p.optString("last_name") + " " + p.optString("first_name") + " " + p.optString("middle_name")).trim();
        JSONObject course = bundle.optJSONObject("course");
        String finishCp = course != null ? course.optString("finish_cp_id", "") : "";
        if (finishCp.isEmpty()) finishCp = prefs.getString("finish_cp_id", "FINISH");
        int maxCourse = course != null ? course.optInt("max_course_time_sec", prefs.getInt("max_course_time_sec", 7200)) : prefs.getInt("max_course_time_sec", 7200);
        SharedPreferences.Editor edit = prefs.edit().putString("participant_id", p.optString("participant_id")).putInt("bib_number", p.optInt("bib_number")).putString("full_name", full).putString("course_id", p.optString("course_id")).putString("planned_start_time", p.optString("planned_start_time")).putString("status", STATUS_REGISTERED).putString("finish_cp_id", finishCp.isEmpty() ? "FINISH" : finishCp).putInt("max_course_time_sec", maxCourse > 0 ? maxCourse : prefs.getInt("max_course_time_sec", 7200));
        if (course != null) edit.putString("course_type", course.optString("course_type", "ORDERED")).putString("choice_mode", course.optString("choice_mode", "TARGET_COUNT")).putInt("target_control_count", course.optInt("target_control_count", 0)).putInt("late_penalty_per_started_minute", course.optInt("late_penalty_per_started_minute", 0));
        edit.apply();
    }
    private void fetchEventBundleThen(Runnable ok) { String url = apiBase() + "?token=" + enc(prefs.getString("event_token", "")); getJson(url, obj -> runOnUiThread(() -> { try { applyServerTimeFromResponse(obj); JSONObject e = obj.getJSONObject("event"); prefs.edit().putString("event_name", e.optString("event_name")).putString("start_mode", e.optString("start_mode", "SELF_START")).putString("finish_cp_id", e.optString("finish_cp_id", "FINISH")).putInt("max_course_time_sec", e.optInt("max_course_time_sec", 7200)).putString("after_timeout_behavior", e.optString("after_timeout_behavior", "ACCEPT_WITH_LATE_FLAG")).apply(); ok.run(); } catch (Exception ex) { toast(ex.getMessage()); } })); }
    private void handleNfcIntent(Intent intent) { String action = intent.getAction(); if (action == null || !action.startsWith("android.nfc")) return; String payload = readNfcPayload(intent); if (payload == null || payload.trim().isEmpty()) { toast("NFC метка не прочитана"); return; } handleCpPayload(payload, "NFC"); }
    private String readNfcPayload(Intent intent) { try { android.os.Parcelable[] raw = intent.getParcelableArrayExtra(NfcAdapter.EXTRA_NDEF_MESSAGES); if (raw != null && raw.length > 0) { NdefMessage msg = (NdefMessage) raw[0]; for (NdefRecord rec : msg.getRecords()) { byte[] data = rec.getPayload(); if (data == null || data.length == 0) continue; String s = new String(data, StandardCharsets.UTF_8); if (s.startsWith("{")) return s; if (data.length > 3) { String t = new String(data, 3, data.length - 3, StandardCharsets.UTF_8); if (t.startsWith("{")) return t; } } } Tag tag = intent.getParcelableExtra(NfcAdapter.EXTRA_TAG); if (tag != null) { Ndef ndef = Ndef.get(tag); if (ndef != null) { ndef.connect(); NdefMessage msg = ndef.getNdefMessage(); ndef.close(); if (msg != null) for (NdefRecord rec : msg.getRecords()) { String s = new String(rec.getPayload(), StandardCharsets.UTF_8); if (s.startsWith("{")) return s; } } } } catch (Exception ignored) {} return null; }
    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == QR_SCAN_REQUEST) {
            if (resultCode == RESULT_OK && data != null) {
                String contents = data.getStringExtra("qr_contents");
                String mode = data.getStringExtra("mode");
                if (mode == null || mode.isEmpty()) mode = scanMode;
                if (contents != null && !contents.trim().isEmpty()) {
                    if ("EVENT".equals(mode)) handleEventQr(contents); else handleCpPayload(contents, "QR");
                } else {
                    toast("QR не прочитан");
                }
            } else if (resultCode != RESULT_CANCELED) {
                String error = data != null ? data.getStringExtra("error") : "";
                toast(error == null || error.isEmpty() ? "Сканирование QR не выполнено" : error);
            }
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }
    private void showManualQrScreen(String mode) {
        base("Ручной ввод QR");
        root.addView(text("Вставьте текст QR-кода. Это запасной режим, если камера или сканер QR не открывается на телефоне.", 15, false));
        EditText raw = input("{\"type\":...}");
        raw.setSingleLine(false);
        raw.setMinLines(4);
        root.addView(raw);
        btn("Обработать QR", v -> {
            String value = raw.getText().toString().trim();
            if (value.isEmpty()) { toast("Введите текст QR"); return; }
            if ("EVENT".equals(mode)) handleEventQr(value); else handleCpPayload(value, "QR_MANUAL");
        });
        btn("Назад", v -> route());
    }
    private void handleEventQr(String raw) { try { JSONObject o = new JSONObject(raw); if (!"event_connect".equals(o.optString("type"))) { toast("Это не QR соревнования"); return; } prefs.edit().putString("event_id", o.optString("event_id")).putString("event_name", o.optString("event_name")).putString("server_url", cleanUrl(o.optString("server_url"))).putString("event_token", o.optString("event_token")).apply(); fetchEventBundleThen(() -> runOnUiThread(this::showRegistrationScreen)); } catch (Exception e) { toast("Не удалось прочитать QR соревнования: " + e.getMessage()); } }
    private void handleCpPayload(String raw, String markType) { try { if (!STATUS_ON_COURSE.equals(prefs.getString("status", "")) && !STATUS_TIME_EXCEEDED.equals(prefs.getString("status", ""))) { toast("Сначала стартуйте"); return; } JSONObject cp = new JSONObject(raw); if (!"cp_mark".equals(cp.optString("type"))) { toast("Это не QR/NFC КП"); return; } if (cp.optString("cp_id").isEmpty()) { toast("В метке нет cp_id"); return; } saveMark(cp, markType); } catch (Exception e) { toast("Ошибка отметки: " + e.getMessage()); } }
    private void saveMark(JSONObject cp, String markType) throws Exception { Location loc = lastLocation(); String now = trustedIsoNow(); JSONObject mark = new JSONObject(); mark.put("mark_id", UUID.randomUUID().toString()); mark.put("event_id", prefs.getString("event_id", "")); mark.put("participant_id", prefs.getString("participant_id", "")); mark.put("bib_number", prefs.getInt("bib_number", 0)); mark.put("cp_id", cp.optString("cp_id")); mark.put("mark_type", markType); mark.put("timestamp_device", now);
        mark.put("timestamp_phone_wall", isoNow());
        mark.put("time_source", isServerTimeAvailable() ? "SERVER_MONOTONIC" : "DEVICE_FALLBACK");
        long timeDiff = Math.abs(System.currentTimeMillis() - trustedNowMillis());
        if (timeDiff > 120000) mark.put("client_time_flag", "DEVICE_TIME_MISMATCH");
        mark.put("device_id", deviceId()); if (loc != null) { mark.put("device_lat", loc.getLatitude()); mark.put("device_lon", loc.getLongitude()); mark.put("device_accuracy_m", loc.hasAccuracy() ? loc.getAccuracy() : JSONObject.NULL); } if (cp.has("lat")) mark.put("cp_lat_from_tag", cp.optDouble("lat")); if (cp.has("lon")) mark.put("cp_lon_from_tag", cp.optDouble("lon")); if (cp.has("radius_m")) mark.put("cp_radius_from_tag", cp.optDouble("radius_m")); mark.put("raw_tag_json", cp); if (STATUS_TIME_EXCEEDED.equals(prefs.getString("status", ""))) mark.put("client_flag", "LATE_MARK"); db.insertMark(mark); toast("КП " + cp.optString("cp_id") + " отмечен"); String finish = prefs.getString("finish_cp_id", "FINISH"); if (finish.equals(cp.optString("cp_id")) || cp.optBoolean("is_finish")) { prefs.edit().putString("status", STATUS_FINISHED).putString("finish_time", now).apply(); stopTrackService(); syncMarks(); showFinishScreen(); } else { syncMarksSilent(); showMarkScreen(); } }
    private void syncMarks() { syncMarksInternal(true); } private void syncMarksSilent() { syncMarksInternal(false); }
    private void syncMarksInternal(boolean visible) {
        JSONArray arr = db.unsyncedMarks();
        if (arr.length() == 0) {
            syncTracksInternal(visible);
            return;
        }
        try {
            JSONObject data = new JSONObject();
            data.put("event_token", prefs.getString("event_token", ""));
            data.put("marks", arr);
            postJson(apiBase() + "/marks/bulk", data, obj -> runOnUiThread(() -> {
                if (obj.optBoolean("ok")) {
                    applyServerTimeFromResponse(obj);
                    db.markAllSynced(arr);
                    syncTracksInternal(visible);
                    if (visible) toast("Отметки синхронизированы: " + arr.length());
                    route();
                } else if (visible) toast("Ошибка синхронизации отметок");
            }));
        } catch (Exception e) { if (visible) toast(e.getMessage()); }
    }
    private void syncTracksInternal(boolean visible) {
        JSONArray arr = db.unsyncedTracks();
        if (arr.length() == 0) {
            if (visible) toast("Нет неотправленных отметок и GPS-точек");
            return;
        }
        try {
            JSONObject data = new JSONObject();
            data.put("event_token", prefs.getString("event_token", ""));
            data.put("track_points", arr);
            postJson(apiBase() + "/tracks/bulk", data, obj -> runOnUiThread(() -> {
                if (obj.optBoolean("ok")) {
                    applyServerTimeFromResponse(obj);
                    db.markTracksSynced(arr);
                    if (visible) toast("GPS-трек синхронизирован: " + arr.length());
                } else if (visible) toast("Ошибка синхронизации GPS-трека");
            }));
        } catch (Exception e) { if (visible) toast(e.getMessage()); }
    }
    private Location lastLocation() {
        try {
            if (liveLocation != null) return liveLocation;
            LocationManager lm = (LocationManager) getSystemService(LOCATION_SERVICE);
            Location gps = null, net = null;
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) gps = lm.getLastKnownLocation(LocationManager.GPS_PROVIDER);
            if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) net = lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER);
            if (gps == null) return net;
            if (net == null) return gps;
            return gps.getTime() > net.getTime() ? gps : net;
        } catch (Exception e) { return null; }
    }
    private void startLocationUpdates() {
        try {
            LocationManager lm = (LocationManager) getSystemService(LOCATION_SERVICE);
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
                lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000, 1, this);
            }
            if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
                lm.requestLocationUpdates(LocationManager.NETWORK_PROVIDER, 5000, 5, this);
            }
        } catch (Exception ignored) {}
    }
    private void stopLocationUpdates() {
        try { ((LocationManager) getSystemService(LOCATION_SERVICE)).removeUpdates(this); } catch (Exception ignored) {}
    }
    @Override public void onLocationChanged(Location location) {
        liveLocation = location;
        if (STATUS_ON_COURSE.equals(prefs.getString("status", "")) || STATUS_TIME_EXCEEDED.equals(prefs.getString("status", ""))) {
            long now = SystemClock.elapsedRealtime();
            if (now - lastTrackSavedElapsedMs >= TRACK_MIN_INTERVAL_MS) {
                lastTrackSavedElapsedMs = now;
                saveTrackPoint(location);
                syncTracksInternal(false);
            }
        }
    }
    @Override public void onProviderEnabled(String provider) {}
    @Override public void onProviderDisabled(String provider) {}
    @Override public void onStatusChanged(String provider, int status, Bundle extras) {}
    private void saveTrackPoint(Location loc) {
        try {
            if (loc == null) return;
            JSONObject point = new JSONObject();
            point.put("track_point_id", UUID.randomUUID().toString());
            point.put("event_id", prefs.getString("event_id", ""));
            point.put("participant_id", prefs.getString("participant_id", ""));
            point.put("bib_number", prefs.getInt("bib_number", 0));
            point.put("timestamp_device", trustedIsoNow());
            point.put("timestamp_phone_wall", isoNow());
            point.put("time_source", isServerTimeAvailable() ? "SERVER_SYNC" : "DEVICE_FALLBACK");
            point.put("device_id", deviceId());
            point.put("lat", loc.getLatitude());
            point.put("lon", loc.getLongitude());
            point.put("accuracy_m", loc.hasAccuracy() ? loc.getAccuracy() : JSONObject.NULL);
            point.put("speed_mps", loc.hasSpeed() ? loc.getSpeed() : JSONObject.NULL);
            point.put("altitude_m", loc.hasAltitude() ? loc.getAltitude() : JSONObject.NULL);
            db.insertTrackPoint(point);
        } catch (Exception ignored) {}
    }
    private void getJson(String url, JsonCallback cb) { new Thread(() -> { try { cb.done(new JSONObject(http("GET", url, null))); } catch (Exception e) { runOnUiThread(() -> toast("Сеть: " + e.getMessage())); } }).start(); }
    private void postJson(String url, JSONObject data, JsonCallback cb) { new Thread(() -> { try { cb.done(new JSONObject(http("POST", url, data.toString()))); } catch (Exception e) { runOnUiThread(() -> toast("Сеть: " + e.getMessage())); } }).start(); }
    private String http(String method, String urlStr, String body) throws Exception { URL url = new URL(urlStr); HttpURLConnection c = (HttpURLConnection) url.openConnection(); c.setRequestMethod(method); c.setConnectTimeout(5000); c.setReadTimeout(8000); c.setRequestProperty("Accept", "application/json"); if (body != null) { c.setDoOutput(true); c.setRequestProperty("Content-Type", "application/json; charset=utf-8"); try (OutputStream os = c.getOutputStream()) { os.write(body.getBytes(StandardCharsets.UTF_8)); } } InputStream is = c.getResponseCode() >= 400 ? c.getErrorStream() : c.getInputStream(); BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8)); StringBuilder sb = new StringBuilder(); String line; while ((line = br.readLine()) != null) sb.append(line); return sb.toString(); }
    private String apiBase() { return cleanUrl(prefs.getString("server_url", "")) + "/api/events/" + prefs.getString("event_id", ""); }
    private String cleanUrl(String s) { if (s == null) return ""; s = s.trim(); while (s.endsWith("/")) s = s.substring(0, s.length()-1); return s; }
    private String enc(String s) { try { return java.net.URLEncoder.encode(s == null ? "" : s, "UTF-8"); } catch (Exception e) { return ""; } }
    private String deviceId() { String id = prefs.getString("device_id", ""); if (id.isEmpty()) { id = UUID.randomUUID().toString(); prefs.edit().putString("device_id", id).apply(); } return id; }
    private void toast(String s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }
    private void clearParticipantOnly() { stopTrackService(); prefs.edit().remove("participant_id").remove("bib_number").remove("full_name").remove("course_id").remove("planned_start_time").remove("actual_start_time").remove("finish_time").remove("status").apply(); db.clearMarks(); }
    private void clearEvent() { prefs.edit().remove("event_id").remove("event_name").remove("event_token").remove("server_url").apply(); }

    private void applyServerTimeFromResponse(JSONObject obj) {
        long epochMs = obj.optLong("server_time_epoch_ms", 0);
        if (epochMs <= 0) return;
        prefs.edit()
                .putLong("server_epoch_at_sync_ms", epochMs)
                .putLong("elapsed_at_sync_ms", SystemClock.elapsedRealtime())
                .putLong("phone_wall_at_sync_ms", System.currentTimeMillis())
                .apply();
    }
    private boolean isServerTimeAvailable() {
        long serverEpoch = prefs.getLong("server_epoch_at_sync_ms", 0);
        long elapsedAtSync = prefs.getLong("elapsed_at_sync_ms", 0);
        return serverEpoch > 0 && elapsedAtSync > 0 && SystemClock.elapsedRealtime() >= elapsedAtSync;
    }
    private long trustedNowMillis() {
        long serverEpoch = prefs.getLong("server_epoch_at_sync_ms", 0);
        long elapsedAtSync = prefs.getLong("elapsed_at_sync_ms", 0);
        long elapsedNow = SystemClock.elapsedRealtime();
        if (serverEpoch > 0 && elapsedAtSync > 0 && elapsedNow >= elapsedAtSync) {
            return serverEpoch + (elapsedNow - elapsedAtSync);
        }
        return System.currentTimeMillis();
    }
    private String trustedIsoNow() {
        SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSXXX", Locale.US);
        return sdf.format(new Date(trustedNowMillis()));
    }
    private String serverTimeStatusText() {
        if (!isServerTimeAvailable()) return "Время: не синхронизировано с сервером";
        long diffSec = Math.abs(System.currentTimeMillis() - trustedNowMillis()) / 1000;
        if (diffSec > 120) return "Время: серверное, часы телефона отличаются на " + diffSec + " сек.";
        return "Время: синхронизировано с сервером";
    }

    private String isoNow() { SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSXXX", Locale.US); return sdf.format(new Date()); }
    private long parseIsoMillis(String s) { if (s == null || s.isEmpty()) return 0; try { String x = s.replace("Z", "+00:00"); if (x.length() >= 25 && x.charAt(22) == ':') x = x.substring(0,22) + x.substring(23); SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSZ", Locale.US); return sdf.parse(x).getTime(); } catch (Exception ignored) {} try { String x = s.replace("Z", "+0000"); if (x.length() >= 22 && (x.charAt(19) == '+' || x.charAt(19) == '-')) x = x.substring(0,22) + x.substring(23); SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssZ", Locale.US); return sdf.parse(x).getTime(); } catch (Exception ignored) {} return 0; }
    private String fmtDuration(long sec) { return String.format(Locale.US, "%02d:%02d:%02d", sec/3600, (sec%3600)/60, sec%60); }
    interface JsonCallback { void done(JSONObject obj) throws Exception; }
    static class LocalDb extends SQLiteOpenHelper {
        LocalDb(Context c) { super(c, "participant_marks.db", null, 2); }
        public void onCreate(SQLiteDatabase db) {
            db.execSQL("CREATE TABLE IF NOT EXISTS marks(mark_id TEXT PRIMARY KEY, cp_id TEXT, timestamp_device TEXT, mark_type TEXT, raw_json TEXT, sync_status TEXT)");
            db.execSQL("CREATE TABLE IF NOT EXISTS track_points(track_point_id TEXT PRIMARY KEY, timestamp_device TEXT, raw_json TEXT, sync_status TEXT)");
        }
        public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) { onCreate(db); }
        void insertMark(JSONObject mark) throws Exception {
            SQLiteDatabase d = getWritableDatabase(); ContentValues v = new ContentValues();
            v.put("mark_id", mark.getString("mark_id")); v.put("cp_id", mark.getString("cp_id")); v.put("timestamp_device", mark.getString("timestamp_device")); v.put("mark_type", mark.getString("mark_type")); v.put("raw_json", mark.toString()); v.put("sync_status", "PENDING");
            d.insertWithOnConflict("marks", null, v, SQLiteDatabase.CONFLICT_IGNORE);
        }
        void insertTrackPoint(JSONObject point) throws Exception {
            SQLiteDatabase d = getWritableDatabase(); ContentValues v = new ContentValues();
            v.put("track_point_id", point.getString("track_point_id")); v.put("timestamp_device", point.getString("timestamp_device")); v.put("raw_json", point.toString()); v.put("sync_status", "PENDING");
            d.insertWithOnConflict("track_points", null, v, SQLiteDatabase.CONFLICT_IGNORE);
        }
        JSONArray unsyncedMarks() { JSONArray arr = new JSONArray(); Cursor c = getReadableDatabase().rawQuery("SELECT raw_json FROM marks WHERE sync_status!='SYNCED' ORDER BY timestamp_device", null); try { while (c.moveToNext()) arr.put(new JSONObject(c.getString(0))); } catch(Exception ignored) {} finally { c.close(); } return arr; }
        JSONArray unsyncedTracks() { JSONArray arr = new JSONArray(); Cursor c = getReadableDatabase().rawQuery("SELECT raw_json FROM track_points WHERE sync_status!='SYNCED' ORDER BY timestamp_device", null); try { while (c.moveToNext()) arr.put(new JSONObject(c.getString(0))); } catch(Exception ignored) {} finally { c.close(); } return arr; }
        void markAllSynced(JSONArray arr) { SQLiteDatabase d = getWritableDatabase(); try { for (int i=0;i<arr.length();i++) d.execSQL("UPDATE marks SET sync_status='SYNCED' WHERE mark_id=?", new Object[]{arr.getJSONObject(i).getString("mark_id")}); } catch(Exception ignored) {} }
        void markTracksSynced(JSONArray arr) { SQLiteDatabase d = getWritableDatabase(); try { for (int i=0;i<arr.length();i++) d.execSQL("UPDATE track_points SET sync_status='SYNCED' WHERE track_point_id=?", new Object[]{arr.getJSONObject(i).getString("track_point_id")}); } catch(Exception ignored) {} }
        int unsyncedCount() { Cursor c = getReadableDatabase().rawQuery("SELECT COUNT(*) FROM marks WHERE sync_status!='SYNCED'", null); try { return c.moveToFirst() ? c.getInt(0) : 0; } finally { c.close(); } }
        int unsyncedTrackCount() { Cursor c = getReadableDatabase().rawQuery("SELECT COUNT(*) FROM track_points WHERE sync_status!='SYNCED'", null); try { return c.moveToFirst() ? c.getInt(0) : 0; } finally { c.close(); } }
        String lastMarkSummary() { Cursor c = getReadableDatabase().rawQuery("SELECT cp_id,timestamp_device,mark_type,sync_status FROM marks ORDER BY timestamp_device DESC LIMIT 1", null); try { if (c.moveToFirst()) return "КП " + c.getString(0) + " — " + c.getString(1) + " — " + c.getString(2) + " — " + c.getString(3); } finally { c.close(); } return ""; }
        String allMarksText() { StringBuilder sb = new StringBuilder(); Cursor c = getReadableDatabase().rawQuery("SELECT cp_id,timestamp_device,mark_type,sync_status FROM marks ORDER BY timestamp_device", null); try { while (c.moveToNext()) sb.append("КП ").append(c.getString(0)).append(" — ").append(c.getString(1)).append(" — ").append(c.getString(2)).append(" — ").append(c.getString(3)).append("\n"); } finally { c.close(); } return sb.length() == 0 ? "Отметок пока нет" : sb.toString(); }
        void clearMarks() { getWritableDatabase().delete("marks", null, null); getWritableDatabase().delete("track_points", null, null); }
    }

}
