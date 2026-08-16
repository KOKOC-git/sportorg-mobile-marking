package ru.mobilemarking.judge;

import android.Manifest;
import android.app.Activity;
import android.app.PendingIntent;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.location.Location;
import android.location.LocationManager;
import android.nfc.NdefMessage;
import android.nfc.NdefRecord;
import android.nfc.NfcAdapter;
import android.nfc.Tag;
import android.nfc.tech.Ndef;
import android.nfc.tech.NdefFormatable;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.ArrayAdapter;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Space;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.MultiFormatWriter;
import com.google.zxing.common.BitMatrix;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.charset.Charset;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;

public class MainActivity extends Activity {
    private static final int QR_SCAN_REQUEST = 501;
    private static final int CSV_IMPORT_REQUEST = 902;
    private SharedPreferences prefs;
    private JudgeDb db;
    private NfcAdapter nfcAdapter;
    private LinearLayout root;
    private String pendingNfcPayload = "";
    private String pendingScanMode = "";
    private String pendingScanPrompt = "";
    private String currentTab = "events";
    private final int C_BG = Color.rgb(245, 247, 251);
    private final int C_CARD = Color.WHITE;
    private final int C_TEXT = Color.rgb(23, 32, 51);
    private final int C_MUTED = Color.rgb(104, 117, 138);
    private final int C_PRIMARY = Color.rgb(37, 99, 235);
    private final int C_OK = Color.rgb(22, 163, 74);
    private final int C_WARN = Color.rgb(245, 158, 11);
    private static final String DEFAULT_SERVER_URL = "https://marks.24virtual-tour.ru";

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        setupSystemBars();
        prefs = getSharedPreferences("judge_state", MODE_PRIVATE);
        migrateDefaultServer();
        db = new JudgeDb(this);
        nfcAdapter = NfcAdapter.getDefaultAdapter(this);
        requestBasicPermissions();
        routeStartScreen();
    }

    @Override protected void onResume() {
        super.onResume();
        enableNfcForeground();
    }

    @Override protected void onPause() {
        super.onPause();
        if (nfcAdapter != null) nfcAdapter.disableForegroundDispatch(this);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (!pendingNfcPayload.isEmpty()) {
            Tag tag = intent.getParcelableExtra(NfcAdapter.EXTRA_TAG);
            if (tag == null) return;
            if (writeNfc(tag, pendingNfcPayload)) {
                toast("NFC метка записана");
                pendingNfcPayload = "";
                showHome();
            } else {
                toast("Не удалось записать NFC");
            }
            return;
        }

        String payload = readNfcPayload(intent);
        if (payload != null && !payload.trim().isEmpty()) handleScanPayload(payload, "NFC");
    }

    private void requestBasicPermissions() {
        java.util.ArrayList<String> perms = new java.util.ArrayList<>();
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) perms.add(Manifest.permission.ACCESS_FINE_LOCATION);
        if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) perms.add(Manifest.permission.ACCESS_COARSE_LOCATION);
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) perms.add(Manifest.permission.CAMERA);
        if (!perms.isEmpty()) requestPermissions(perms.toArray(new String[0]), 20);
    }

    private void enableNfcForeground() {
        if (nfcAdapter == null) return;
        Intent intent = new Intent(this, getClass()).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pendingIntent = PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_MUTABLE);
        nfcAdapter.enableForegroundDispatch(this, pendingIntent, null, null);
    }

    private void setupSystemBars() {
        try {
            getWindow().setStatusBarColor(C_BG);
            getWindow().setNavigationBarColor(C_BG);
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        } catch (Exception ignored) {}
    }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private int systemBarHeight(String name) {
        int id = getResources().getIdentifier(name, "dimen", "android");
        return id > 0 ? getResources().getDimensionPixelSize(id) : 0;
    }

    private GradientDrawable bg(int color, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp((int) radiusDp));
        return g;
    }

    private GradientDrawable bgStroke(int color, float radiusDp, int strokeColor) {
        GradientDrawable g = bg(color, radiusDp);
        g.setStroke(dp(1), strokeColor);
        return g;
    }

    private void base(String title) {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(C_BG);
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(16), systemBarHeight("status_bar_height") + dp(14), dp(16), systemBarHeight("navigation_bar_height") + dp(18));
        scroll.addView(root);

        TextView app = text("Организатор", 13, true);
        app.setTextColor(C_PRIMARY);
        app.setGravity(Gravity.CENTER_HORIZONTAL);
        root.addView(app);

        TextView h = text(title, 25, true);
        h.setGravity(Gravity.CENTER_HORIZONTAL);
        h.setTextColor(C_TEXT);
        root.addView(h);
        setContentView(scroll);
    }

    private LinearLayout card() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setPadding(dp(14), dp(12), dp(14), dp(12));
        c.setBackground(bgStroke(C_CARD, 18, Color.rgb(223, 229, 239)));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(8), 0, dp(10));
        root.addView(c, lp);
        return c;
    }

    private TextView text(String s, int sp, boolean bold) {
        TextView v = new TextView(this);
        v.setText(s);
        v.setTextSize(sp);
        v.setTextColor(C_TEXT);
        v.setLineSpacing(dp(2), 1.0f);
        v.setPadding(0, dp(5), 0, dp(5));
        if (bold) v.setTypeface(Typeface.DEFAULT_BOLD);
        return v;
    }

    private TextView muted(String s) {
        TextView v = text(s, 14, false);
        v.setTextColor(C_MUTED);
        return v;
    }

    private TextView pill(String s, int color) {
        TextView v = text(s, 13, true);
        v.setTextColor(Color.WHITE);
        v.setGravity(Gravity.CENTER);
        v.setPadding(dp(10), dp(5), dp(10), dp(5));
        v.setBackground(bg(color, 999));
        return v;
    }

    private void spacer(int h) {
        Space sp = new Space(this);
        root.addView(sp, new LinearLayout.LayoutParams(1, dp(h)));
    }

    private EditText input(String hint) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setSingleLine(true);
        e.setTextColor(C_TEXT);
        e.setHintTextColor(Color.rgb(148, 163, 184));
        e.setPadding(dp(12), dp(10), dp(12), dp(10));
        e.setBackground(bgStroke(Color.WHITE, 14, Color.rgb(203, 213, 225)));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(6), 0, dp(6));
        e.setLayoutParams(lp);
        return e;
    }

    private Button btn(String label, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTextSize(15);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setBackground(bg(C_PRIMARY, 14));
        b.setPadding(dp(12), dp(10), dp(12), dp(10));
        b.setOnClickListener(l);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(6), 0, dp(6));
        root.addView(b, lp);
        return b;
    }

    private Button secondaryBtn(String label, View.OnClickListener l) {
        Button b = btn(label, l);
        b.setTextColor(C_TEXT);
        b.setBackground(bgStroke(Color.WHITE, 14, Color.rgb(203, 213, 225)));
        return b;
    }

    private Button warnBtn(String label, View.OnClickListener l) {
        Button b = btn(label, l);
        b.setBackground(bg(C_WARN, 14));
        return b;
    }

    private void routeStartScreen() {
        if (prefs.getString("judge_direct_timing_url", "").length() > 0) {
            openWeb(prefs.getString("judge_direct_timing_url", ""));
            return;
        }
        if (prefs.getString("organizer_token", "").isEmpty() && prefs.getString("event_id", "").isEmpty()) {
            showLoginPage();
        } else if (!prefs.getString("organizer_token", "").isEmpty() && prefs.getString("event_id", "").isEmpty()) {
            showEventsPage();
        } else {
            showEventMenuPage();
        }
    }

    private Button smallNavButton(String label, String tab) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(13);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setTextColor(tab.equals(currentTab) ? Color.WHITE : C_TEXT);
        b.setBackground(tab.equals(currentTab) ? bg(C_PRIMARY, 999) : bgStroke(Color.WHITE, 999, Color.rgb(203, 213, 225)));
        b.setOnClickListener(v -> {
            if ("events".equals(tab)) showEventsPage();
            else if ("menu".equals(tab)) showEventMenuPage();
            else if ("timing".equals(tab)) showTimingPage();
            else if ("placement".equals(tab)) showPlacementPage();
            else if ("settings".equals(tab)) showSettingsPage();
        });
        return b;
    }

    private void bottomMenu() {
        LinearLayout nav = new LinearLayout(this);
        nav.setOrientation(LinearLayout.HORIZONTAL);
        nav.setGravity(Gravity.CENTER);
        nav.setPadding(0, dp(8), 0, dp(4));
        String[][] items = new String[][]{
                {"События", "events"},
                {"Меню", "menu"},
                {"Тайминг", "timing"},
                {"КП", "placement"},
                {"Ещё", "settings"}
        };
        for (String[] it : items) {
            Button b = smallNavButton(it[0], it[1]);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, -2, 1);
            lp.setMargins(dp(2), 0, dp(2), 0);
            nav.addView(b, lp);
        }
        root.addView(nav);
    }

    private boolean isUpcoming(JSONObject e) {
        String d = e.optString("start_date", "");
        if (d == null || d.isEmpty()) return true;
        String today = new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(new Date());
        return d.compareTo(today) >= 0;
    }

    private JSONArray sortedEvents(JSONArray src, boolean upcoming) throws Exception {
        ArrayList<JSONObject> list = new ArrayList<>();
        for (int i = 0; i < src.length(); i++) {
            JSONObject e = src.getJSONObject(i);
            if (isUpcoming(e) == upcoming) list.add(e);
        }
        Collections.sort(list, (a, b) -> {
            String da = a.optString("start_date", "");
            String dbs = b.optString("start_date", "");
            int cmp = da.compareTo(dbs);
            return upcoming ? cmp : -cmp;
        });
        JSONArray out = new JSONArray();
        for (JSONObject e : list) out.put(e);
        return out;
    }

    private void addEventCard(JSONObject e) {
        LinearLayout c = card();
        c.addView(text(e.optString("event_name", e.optString("event_id")), 18, true));
        String meta = e.optString("start_date", "дата не указана");
        if (!e.optString("location", "").isEmpty()) meta += " · " + e.optString("location");
        c.addView(muted(meta));
        c.addView(muted(e.optString("event_id")));
        final JSONObject ev = e;
        Button open = new Button(this);
        open.setText("Открыть мероприятие");
        open.setAllCaps(false);
        open.setTextColor(Color.WHITE);
        open.setTypeface(Typeface.DEFAULT_BOLD);
        open.setBackground(bg(C_PRIMARY, 14));
        open.setOnClickListener(v -> connectOrganizerEvent(ev));
        c.addView(open);
    }

    private void showHome() {
        routeStartScreen();
    }

    private void showLoginPage() {
        base("Вход");
        LinearLayout info = card();
        info.addView(text("Вход организатора", 19, true));
        info.addView(muted("Введите email и пароль организатора. Уникальная ссылка / QR используется отдельно — для быстрого подключения мероприятия или входа судьи этапа."));

        EditText email = input("email организатора");
        email.setInputType(InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        EditText password = input("пароль");
        password.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        root.addView(email);
        root.addView(password);

        btn("Войти как организатор", v -> {
            try {
                JSONObject data = new JSONObject();
                data.put("email", email.getText().toString().trim());
                data.put("password", password.getText().toString());
                data.put("device_name", android.os.Build.MODEL);
                String savedBase = cleanUrl(prefs.getString("server_url", ""));
                final String baseUrl = savedBase.isEmpty() ? DEFAULT_SERVER_URL : savedBase;
                postJson(baseUrl + "/api/organizer/mobile/login", data, obj -> runOnUiThread(() -> {
                    try {
                        prefs.edit()
                                .putString("server_url", baseUrl)
                                .putString("organizer_token", obj.optString("organizer_token"))
                                .putString("organizer_name", obj.optJSONObject("organizer") == null ? "" : obj.optJSONObject("organizer").optString("display_name"))
                                .putString("organizer_events_json", obj.optJSONArray("events") == null ? "[]" : obj.optJSONArray("events").toString())
                                .apply();
                        toast("Вход выполнен");
                        showEventsPage();
                    } catch (Exception e) {
                        toast(e.getMessage());
                    }
                }));
            } catch (Exception e) {
                toast(e.getMessage());
            }
        });
        secondaryBtn("Войти по уникальной ссылке / QR", v -> startQrScan("EVENT", "QR или ссылка организатора/судьи этапа"));

        LinearLayout judge = card();
        judge.addView(text("Судья этапа", 17, true));
        judge.addView(muted("Если судья входит по уникальной ссылке этапа, после подключения сразу откроется веб-тайминг. Записи тайминга будут храниться локально в телефоне до выгрузки на сервер."));
    }

    private void showOrganizerLogin() {
        showLoginPage();
    }

    private void showOrganizerEvents() {
        showEventsPage();
    }

    private void showEventsPage() {
        currentTab = "events";
        base("Мероприятия");
        String token = prefs.getString("organizer_token", "");
        if (token.isEmpty()) {
            LinearLayout c = card();
            c.addView(text("Вход не выполнен", 18, true));
            c.addView(muted("Войдите как организатор или подключитесь по уникальной ссылке."));
            btn("Войти", v -> showLoginPage());
            secondaryBtn("Подключиться по ссылке / QR", v -> startQrScan("EVENT", "QR или ссылка организатора"));
            return;
        }

        LinearLayout top = card();
        top.addView(text("Ваши мероприятия", 19, true));
        top.addView(muted("Актуальные мероприятия показаны сверху: ближайшее — первым, затем последующие по планируемой дате проведения. Прошедшие находятся ниже."));
        btn("Обновить список", v -> fetchOrganizerEvents());
        secondaryBtn("Создать новое мероприятие", v -> showCreateEventPage());

        try {
            JSONArray arr = new JSONArray(prefs.getString("organizer_events_json", "[]"));
            JSONArray upcoming = sortedEvents(arr, true);
            JSONArray past = sortedEvents(arr, false);

            LinearLayout up = card();
            up.addView(text("Актуальные", 18, true));
            if (upcoming.length() == 0) up.addView(muted("Актуальных мероприятий пока нет."));
            for (int i = 0; i < upcoming.length(); i++) addEventCard(upcoming.getJSONObject(i));

            LinearLayout old = card();
            old.addView(text("Прошедшие", 18, true));
            if (past.length() == 0) old.addView(muted("Прошедших мероприятий пока нет."));
            for (int i = 0; i < past.length(); i++) addEventCard(past.getJSONObject(i));
        } catch (Exception e) {
            toast(e.getMessage());
        }
        bottomMenu();
    }

    private void fetchOrganizerEvents() {
        String token = prefs.getString("organizer_token", "");
        if (token.isEmpty()) {
            showOrganizerLogin();
            return;
        }
        getJson(cleanUrl(prefs.getString("server_url", "")) + "/api/organizer/mobile/events?token=" + enc(token), obj -> runOnUiThread(() -> {
            try {
                prefs.edit().putString("organizer_events_json", obj.optJSONArray("events") == null ? "[]" : obj.optJSONArray("events").toString()).apply();
                toast("Список обновлён");
                showOrganizerEvents();
            } catch (Exception e) {
                toast(e.getMessage());
            }
        }));
    }

    private void connectOrganizerEvent(JSONObject e) {
        prefs.edit()
                .putString("event_id", e.optString("event_id"))
                .putString("event_name", e.optString("event_name"))
                .putString("server_url", cleanUrl(e.optString("server_url", prefs.getString("server_url", ""))))
                .putString("event_token", e.optString("event_token"))
                .putString("timing_url", cleanUrl(e.optString("server_url", prefs.getString("server_url", ""))) + "/timing-lite/" + e.optString("event_id") + "?token=" + e.optString("event_token"))
                .apply();
        toast("Мероприятие подключено");
        showEventMenuPage();
    }

    private boolean handleOrganizerConnectUrl(String raw) {
        try {
            Uri u = Uri.parse(raw);
            if ((raw.contains("/timing/") || raw.contains("/timing-lite/")) && u.getQueryParameter("token") != null) {
                String serverOnly = u.getScheme() + "://" + u.getHost();
                if (u.getPort() > 0) serverOnly += ":" + u.getPort();
                String cleanTiming = raw.replace("/timing/", "/timing-lite/");
                prefs.edit().putString("server_url", cleanUrl(serverOnly)).putString("judge_direct_timing_url", cleanTiming).apply();
                toast("Открываю веб-тайминг судьи");
                openWeb(cleanTiming);
                return true;
            }
            String eventId = u.getQueryParameter("event_id");
            String token = u.getQueryParameter("token");
            if (eventId == null || token == null) return false;
            String server = u.getScheme() + "://" + u.getHost();
            if (u.getPort() > 0) server += ":" + u.getPort();
            prefs.edit()
                    .putString("server_url", cleanUrl(server))
                    .putString("event_id", eventId)
                    .putString("event_token", token)
                    .putString("event_name", eventId)
                    .putString("timing_url", cleanUrl(server) + "/timing-lite/" + eventId + "?token=" + token)
                    .apply();
            toast("Подключено по уникальной ссылке");
            fetchEventBundle();
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private void showWebTimingLinks() {
        showTimingPage();
    }

    private void fetchTimingLinks() {
        String url = cleanUrl(prefs.getString("server_url", "")) + "/api/organizer/mobile/timing-links?token=" + enc(prefs.getString("organizer_token", "")) + "&event_id=" + enc(prefs.getString("event_id", ""));
        getJson(url, obj -> runOnUiThread(() -> {
            try {
                prefs.edit().putString("timing_links_json", obj.optJSONArray("links") == null ? "[]" : obj.optJSONArray("links").toString()).apply();
                toast("Ссылки тайминга загружены");
                showWebTimingLinks();
            } catch (Exception e) {
                toast(e.getMessage());
            }
        }));
    }

    private void openWeb(String url) {
        Intent i = new Intent(this, WebTimingActivity.class);
        i.putExtra("url", url);
        startActivity(i);
    }

    private void showCreateEventPage() {
        currentTab = "events";
        base("Создать мероприятие");
        EditText name = input("Название мероприятия");
        EditText date = input("Дата проведения, например 2026-05-17");
        EditText location = input("Место проведения");
        EditText eventType = input("Тип: Ориентирование, Бег, Туризм");
        eventType.setText("Ориентирование");
        EditText startMode = input("Режим старта: SELF_START или PROTOCOL_START");
        startMode.setText("SELF_START");
        EditText finishCp = input("Код финишного КП");
        finishCp.setText("FINISH");
        EditText visibility = input("Доступ: PUBLIC или PRIVATE");
        visibility.setText("PUBLIC");
        EditText description = input("Описание для участников");
        description.setSingleLine(false);
        description.setMinLines(3);
        root.addView(name);
        root.addView(date);
        root.addView(location);
        root.addView(eventType);
        root.addView(startMode);
        root.addView(finishCp);
        root.addView(visibility);
        root.addView(description);
        btn("Создать", v -> {
            try {
                if (name.getText().toString().trim().isEmpty() || finishCp.getText().toString().trim().isEmpty()) { toast("Введите название и финишный КП"); return; }
                JSONObject data = new JSONObject();
                data.put("event_name", name.getText().toString().trim());
                data.put("start_date", date.getText().toString().trim());
                data.put("location", location.getText().toString().trim());
                data.put("event_type", eventType.getText().toString().trim());
                data.put("start_mode", startMode.getText().toString().trim());
                data.put("finish_cp_id", finishCp.getText().toString().trim());
                data.put("visibility", visibility.getText().toString().trim());
                data.put("description", description.getText().toString().trim());
                data.put("server_url", cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)));
                data.put("max_course_time_sec", "7200");
                data.put("after_timeout_behavior", "ACCEPT_WITH_LATE_FLAG");
                data.put("min_mark_interval_sec", "10");
                data.put("max_gps_accuracy_m", "100");
                data.put("organizer_token", prefs.getString("organizer_token", ""));
                String server = cleanUrl(prefs.getString("server_url", ""));
                postJson(server + "/api/organizer/mobile/events/create", data, obj -> runOnUiThread(() -> {
                    try {
                        JSONObject e = obj.getJSONObject("event");
                        prefs.edit()
                                .putString("event_id", e.optString("event_id"))
                                .putString("event_name", e.optString("event_name"))
                                .putString("event_token", e.optString("event_token"))
                                .putString("timing_url", server + "/timing-lite/" + e.optString("event_id") + "?token=" + e.optString("event_token"))
                                .apply();
                        if (obj.optJSONArray("events") != null) prefs.edit().putString("organizer_events_json", obj.optJSONArray("events").toString()).apply();
                        toast("Мероприятие создано");
                        showEventMenuPage();
                    } catch (Exception ex) {
                        toast(ex.getMessage());
                    }
                }));
            } catch (Exception e) {
                toast(e.getMessage());
            }
        });
        secondaryBtn("Назад", v -> showEventsPage());
        bottomMenu();
    }

    private void showEventMenuPage() {
        currentTab = "menu";
        base("Меню мероприятия");
        String eventName = prefs.getString("event_name", prefs.getString("event_id", ""));
        LinearLayout c = card();
        c.addView(text(eventName.isEmpty() ? "Мероприятие не выбрано" : eventName, 20, true));
        c.addView(muted(prefs.getString("event_id", "")));
        c.addView(muted(prefs.getString("server_url", "")));
        if (eventName.isEmpty()) {
            btn("Выбрать мероприятие", v -> showEventsPage());
            bottomMenu();
            return;
        }

        btn("Открыть веб-тайминг", v -> showTimingPage());
        btn("Участники и результаты", v -> showParticipantsPage());
        btn("Спорные отметки", v -> showIssueMarksPage());
        btn("Дистанции и контрольные пункты", v -> showStructurePage());
        btn("Начать постановку КП", v -> showPlacementPage());
        secondaryBtn("GPS-карта", v -> openWeb(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/public/" + prefs.getString("event_id", "") + "/map"));
        secondaryBtn("Live и настройки", v -> showSettingsPage());

        LinearLayout note = card();
        note.addView(text("Участники и стартовый протокол", 17, true));
        note.addView(muted("Основные действия доступны прямо на Android. Расширенное редактирование дистанций и стартового протокола добавляется следующим этапом."));
        bottomMenu();
    }

    private void showParticipantsPage() {
        currentTab = "menu";
        if (!prefs.contains("organizer_participants_json")) {
            fetchParticipants();
            return;
        }
        base("Участники");
        LinearLayout summary = card();
        summary.addView(text(prefs.getString("event_name", "Мероприятие"), 19, true));
        summary.addView(muted("Стартовые номера, текущие статусы и данные с дистанции."));
        btn("Добавить участника", v -> showParticipantEditor(null));
        secondaryBtn("Импортировать CSV", v -> chooseParticipantCsv());
        btn("Обновить", v -> fetchParticipants());
        renderParticipants();
        secondaryBtn("Назад к мероприятию", v -> showEventMenuPage());
        bottomMenu();
    }

    private void fetchParticipants() {
        String server = cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL));
        String eventId = prefs.getString("event_id", "");
        getJson(server + "/api/public/events/" + enc(eventId) + "/results", obj -> runOnUiThread(() -> {
            JSONArray participants = obj.optJSONArray("participants");
            prefs.edit().putString("organizer_participants_json", participants == null ? "[]" : participants.toString()).apply();
            showParticipantsPage();
        }));
    }

    private void renderParticipants() {
        try {
            JSONArray participants = new JSONArray(prefs.getString("organizer_participants_json", "[]"));
            if (participants.length() == 0) {
                LinearLayout empty = card();
                empty.addView(text("Участников пока нет", 17, true));
                empty.addView(muted("Нажмите «Обновить» или зарегистрируйте участника через приложение участника."));
                return;
            }
            for (int i = 0; i < participants.length(); i++) {
                JSONObject participant = participants.getJSONObject(i);
                LinearLayout row = card();
                String name = participantName(participant);
                int bib = participant.optInt("bib_number", 0);
                row.addView(text("№" + bib + "  " + name, 17, true));
                row.addView(muted("Статус: " + participant.optString("status", "REGISTERED")
                        + " · КП: " + participant.optInt("marks_count", 0)
                        + " · GPS: " + participant.optInt("track_points_count", 0)));
                final JSONObject selected = participant;
                Button manage = new Button(this);
                manage.setText("Управление участником");
                manage.setAllCaps(false);
                manage.setTextColor(C_PRIMARY);
                manage.setBackground(bg(Color.WHITE, 14));
                manage.setOnClickListener(v -> showParticipantActions(selected));
                row.addView(manage);
            }
        } catch (Exception e) {
            toast("Не удалось показать участников: " + e.getMessage());
        }
    }

    private void showParticipantActions(JSONObject participant) {
        base("Участник");
        LinearLayout info = card();
        info.addView(text("№" + participant.optInt("bib_number", 0) + "  " + participantName(participant), 20, true));
        info.addView(muted("Группа: " + participant.optString("group_name", "—")));
        info.addView(muted("Дистанция: " + participant.optString("course_id", "—")));
        info.addView(muted("Статус: " + participant.optString("status", "REGISTERED")));
        info.addView(muted("Отметки КП: " + participant.optInt("marks_count", 0) + " · GPS-точки: " + participant.optInt("track_points_count", 0)));
        String participantId = participant.optString("participant_id", "");
        btn("Редактировать данные", v -> showParticipantEditor(participant));
        btn("Запустить участника", v -> updateParticipantStatus(participantId, "ON_COURSE"));
        secondaryBtn("Вернуть в заявленные", v -> updateParticipantStatus(participantId, "REGISTERED"));
        secondaryBtn("Не финишировал — DNF", v -> updateParticipantStatus(participantId, "DNF"));
        warnBtn("Дисквалифицировать — DSQ", v -> updateParticipantStatus(participantId, "DSQ"));
        secondaryBtn("Назад", v -> showParticipantsPage());
    }

    private void showParticipantEditor(JSONObject participant) {
        boolean editing = participant != null;
        base(editing ? "Редактирование" : "Новый участник");
        LinearLayout form = card();
        EditText bib = input("Стартовый номер (можно оставить пустым)");
        EditText last = input("Фамилия");
        EditText first = input("Имя");
        EditText middle = input("Отчество");
        EditText birthYear = input("Год рождения");
        EditText gender = input("Пол: M или F");
        EditText group = input("Группа");
        EditText organization = input("Команда или организация");
        EditText course = input("Код дистанции");
        EditText qualification = input("Квалификация");
        EditText chip = input("Номер чипа");
        bib.setInputType(InputType.TYPE_CLASS_NUMBER); birthYear.setInputType(InputType.TYPE_CLASS_NUMBER); chip.setInputType(InputType.TYPE_CLASS_NUMBER);
        if (editing) {
            bib.setText(participant.optInt("bib_number", 0) > 0 ? String.valueOf(participant.optInt("bib_number")) : "");
            last.setText(participant.optString("last_name", "")); first.setText(participant.optString("first_name", ""));
            middle.setText(participant.optString("middle_name", "")); birthYear.setText(participant.optString("birth_year", ""));
            gender.setText(participant.optString("gender", "")); group.setText(participant.optString("group_name", ""));
            organization.setText(participant.optString("organization", "")); course.setText(participant.optString("course_id", ""));
            qualification.setText(participant.optString("qualification", "")); chip.setText(participant.optString("chip_number", ""));
        }
        form.addView(bib); form.addView(last); form.addView(first); form.addView(middle); form.addView(birthYear); form.addView(gender);
        form.addView(group); form.addView(organization); form.addView(course); form.addView(qualification); form.addView(chip);
        btn("Сохранить", v -> {
            if (last.getText().toString().trim().isEmpty() || first.getText().toString().trim().isEmpty()) { toast("Введите фамилию и имя"); return; }
            try {
                JSONObject data = new JSONObject();
                data.put("organizer_token", prefs.getString("organizer_token", ""));
                data.put("event_id", prefs.getString("event_id", ""));
                data.put("participant_id", editing ? participant.optString("participant_id", "") : "");
                data.put("bib_number", bib.getText().toString().trim());
                data.put("last_name", last.getText().toString().trim()); data.put("first_name", first.getText().toString().trim());
                data.put("middle_name", middle.getText().toString().trim()); data.put("birth_year", birthYear.getText().toString().trim());
                data.put("gender", gender.getText().toString().trim()); data.put("group_name", group.getText().toString().trim());
                data.put("organization", organization.getText().toString().trim()); data.put("course_id", course.getText().toString().trim());
                data.put("qualification", qualification.getText().toString().trim()); data.put("chip_number", chip.getText().toString().trim());
                postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/participants/save", data,
                        obj -> runOnUiThread(() -> { toast("Участник сохранён"); fetchParticipants(); }));
            } catch (Exception e) { toast(e.getMessage()); }
        });
        secondaryBtn("Отмена", v -> {
            if (editing) showParticipantActions(participant);
            else showParticipantsPage();
        });
    }

    private void chooseParticipantCsv() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("text/*");
        startActivityForResult(intent, CSV_IMPORT_REQUEST);
    }

    private void importParticipantCsv(Uri uri) {
        try (InputStream input = getContentResolver().openInputStream(uri); ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            if (input == null) throw new Exception("Файл не открылся");
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) >= 0) output.write(buffer, 0, read);
            byte[] bytes = output.toByteArray();
            String text = new String(bytes, StandardCharsets.UTF_8);
            if (text.indexOf('\uFFFD') >= 0) text = new String(bytes, Charset.forName("windows-1251"));
            JSONArray participants = parseParticipantCsv(text);
            if (participants.length() == 0) throw new Exception("В файле не найдено участников");
            JSONObject data = new JSONObject();
            data.put("organizer_token", prefs.getString("organizer_token", ""));
            data.put("event_id", prefs.getString("event_id", ""));
            data.put("participants", participants);
            postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/participants/import", data,
                    obj -> runOnUiThread(() -> {
                        toast("Импортировано: " + obj.optInt("total", 0) + " · новых: " + obj.optInt("created", 0) + " · обновлено: " + obj.optInt("updated", 0));
                        fetchParticipants();
                    }));
        } catch (Exception e) {
            toast("Ошибка CSV: " + e.getMessage());
        }
    }

    private JSONArray parseParticipantCsv(String textValue) throws Exception {
        String text = textValue == null ? "" : textValue.replace("\uFEFF", "");
        String firstLine = text.split("\\R", 2).length > 0 ? text.split("\\R", 2)[0] : "";
        char delimiter = countChar(firstLine, ';') >= countChar(firstLine, ',') ? ';' : ',';
        ArrayList<ArrayList<String>> rows = splitCsv(text, delimiter);
        while (!rows.isEmpty() && rows.get(0).size() > 0 && rows.get(0).get(0).toLowerCase(Locale.ROOT).startsWith("sep=")) rows.remove(0);
        if (rows.isEmpty()) throw new Exception("CSV-файл пуст");
        ArrayList<String> header = rows.get(0);
        int lastCol = csvColumn(header, "фамилия", "lastname", "last_name");
        int firstCol = csvColumn(header, "имя", "firstname", "first_name");
        if (lastCol < 0 || firstCol < 0) throw new Exception("Нужны столбцы «Фамилия» и «Имя»");
        int bibCol = csvColumn(header, "номер", "стартовыйномер", "bib", "bibnumber", "bib_number");
        int middleCol = csvColumn(header, "отчество", "middlename", "middle_name");
        int yearCol = csvColumn(header, "годрождения", "год", "birthyear", "birth_year");
        int genderCol = csvColumn(header, "пол", "gender");
        int groupCol = csvColumn(header, "группа", "group", "groupname", "group_name");
        int organizationCol = csvColumn(header, "команда", "организация", "organization", "team");
        int courseCol = csvColumn(header, "дистанция", "course", "courseid", "course_id");
        int qualificationCol = csvColumn(header, "квалификация", "разряд", "qualification");
        int chipCol = csvColumn(header, "чип", "chip", "chipnumber", "chip_number");
        JSONArray result = new JSONArray();
        for (int i = 1; i < rows.size(); i++) {
            ArrayList<String> row = rows.get(i);
            String last = csvValue(row, lastCol), first = csvValue(row, firstCol);
            if (last.isEmpty() && first.isEmpty()) continue;
            if (last.isEmpty() || first.isEmpty()) throw new Exception("Строка " + (i + 1) + ": нужны фамилия и имя");
            String bib = csvValue(row, bibCol);
            if (!bib.isEmpty()) try { if (Integer.parseInt(bib) <= 0) throw new Exception(); } catch (Exception e) { throw new Exception("Строка " + (i + 1) + ": некорректный номер"); }
            JSONObject p = new JSONObject();
            p.put("bib_number", bib); p.put("last_name", last); p.put("first_name", first);
            p.put("middle_name", csvValue(row, middleCol)); p.put("birth_year", csvValue(row, yearCol));
            p.put("gender", normalizeCsvGender(csvValue(row, genderCol))); p.put("group_name", csvValue(row, groupCol));
            p.put("organization", csvValue(row, organizationCol)); p.put("course_id", csvValue(row, courseCol));
            p.put("qualification", csvValue(row, qualificationCol)); p.put("chip_number", csvValue(row, chipCol));
            result.put(p);
        }
        return result;
    }

    private ArrayList<ArrayList<String>> splitCsv(String text, char delimiter) {
        ArrayList<ArrayList<String>> rows = new ArrayList<>();
        ArrayList<String> row = new ArrayList<>();
        StringBuilder cell = new StringBuilder();
        boolean quoted = false;
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            if (ch == '"') {
                if (quoted && i + 1 < text.length() && text.charAt(i + 1) == '"') { cell.append('"'); i++; }
                else quoted = !quoted;
            } else if (ch == delimiter && !quoted) { row.add(cell.toString()); cell.setLength(0); }
            else if ((ch == '\n' || ch == '\r') && !quoted) {
                if (ch == '\r' && i + 1 < text.length() && text.charAt(i + 1) == '\n') i++;
                row.add(cell.toString()); cell.setLength(0);
                boolean nonEmpty = false; for (String value : row) if (!value.trim().isEmpty()) { nonEmpty = true; break; }
                if (nonEmpty) rows.add(row);
                row = new ArrayList<>();
            } else cell.append(ch);
        }
        if (cell.length() > 0 || !row.isEmpty()) { row.add(cell.toString()); rows.add(row); }
        return rows;
    }

    private int csvColumn(ArrayList<String> header, String... aliases) {
        for (int i = 0; i < header.size(); i++) {
            String normalized = header.get(i).toLowerCase(Locale.ROOT).replace("\uFEFF", "").replace(" ", "").replace("-", "").trim();
            for (String alias : aliases) if (normalized.equals(alias)) return i;
        }
        return -1;
    }

    private String csvValue(ArrayList<String> row, int column) { return column >= 0 && column < row.size() ? row.get(column).trim() : ""; }
    private int countChar(String value, char target) { int count = 0; for (int i = 0; i < value.length(); i++) if (value.charAt(i) == target) count++; return count; }
    private String normalizeCsvGender(String value) {
        String clean = value.toLowerCase(Locale.ROOT).trim();
        if (clean.equals("м") || clean.equals("m") || clean.equals("муж") || clean.equals("мужской")) return "M";
        if (clean.equals("ж") || clean.equals("f") || clean.equals("жен") || clean.equals("женский")) return "F";
        return "";
    }

    private void updateParticipantStatus(String participantId, String status) {
        try {
            JSONObject data = new JSONObject();
            data.put("organizer_token", prefs.getString("organizer_token", ""));
            data.put("event_id", prefs.getString("event_id", ""));
            data.put("participant_id", participantId);
            data.put("status", status);
            postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/participant/status", data,
                    obj -> runOnUiThread(() -> { toast("Статус обновлён"); fetchParticipants(); }));
        } catch (Exception e) {
            toast(e.getMessage());
        }
    }

    private void showIssueMarksPage() {
        currentTab = "menu";
        if (!prefs.contains("organizer_issue_marks_json")) {
            fetchIssueMarks();
            return;
        }
        base("Спорные отметки");
        LinearLayout intro = card();
        intro.addView(text("Требуют решения", 19, true));
        intro.addView(muted("Проверьте расстояние до КП и точность GPS перед принятием отметки."));
        btn("Обновить", v -> fetchIssueMarks());
        try {
            JSONArray marks = new JSONArray(prefs.getString("organizer_issue_marks_json", "[]"));
            if (marks.length() == 0) {
                LinearLayout empty = card();
                empty.addView(text("Спорных отметок нет", 17, true));
            }
            for (int i = 0; i < marks.length(); i++) {
                JSONObject mark = marks.getJSONObject(i);
                LinearLayout row = card();
                row.addView(text("КП " + mark.optString("cp_id") + " · №" + mark.optInt("bib_number", 0), 17, true));
                row.addView(muted(participantName(mark)));
                row.addView(muted("Расстояние: " + mark.optString("distance_to_cp_m", "—") + " м · Точность: " + mark.optString("device_accuracy_m", "—") + " м"));
                row.addView(muted("Статус: " + mark.optString("status", "REVIEW")));
                final String markId = mark.optString("mark_id", "");
                Button accept = new Button(this);
                accept.setText("Принять отметку");
                accept.setAllCaps(false);
                accept.setTextColor(Color.WHITE);
                accept.setBackground(bg(C_OK, 14));
                accept.setOnClickListener(v -> acceptIssueMark(markId));
                row.addView(accept);
            }
        } catch (Exception e) {
            toast(e.getMessage());
        }
        secondaryBtn("Назад к мероприятию", v -> showEventMenuPage());
        bottomMenu();
    }

    private void fetchIssueMarks() {
        String server = cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL));
        String token = enc(prefs.getString("organizer_token", ""));
        String eventId = enc(prefs.getString("event_id", ""));
        getJson(server + "/api/organizer/mobile/issues?token=" + token + "&event_id=" + eventId, obj -> runOnUiThread(() -> {
            JSONArray marks = obj.optJSONArray("marks");
            prefs.edit().putString("organizer_issue_marks_json", marks == null ? "[]" : marks.toString()).apply();
            showIssueMarksPage();
        }));
    }

    private void acceptIssueMark(String markId) {
        try {
            JSONObject data = new JSONObject();
            data.put("organizer_token", prefs.getString("organizer_token", ""));
            data.put("event_id", prefs.getString("event_id", ""));
            data.put("mark_id", markId);
            postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/marks/accept", data,
                    obj -> runOnUiThread(() -> { toast("Отметка принята"); fetchIssueMarks(); }));
        } catch (Exception e) {
            toast(e.getMessage());
        }
    }

    private String participantName(JSONObject value) {
        String explicit = value.optString("name", "").trim();
        if (!explicit.isEmpty()) return explicit;
        String combined = (value.optString("last_name", "") + " " + value.optString("first_name", "")).trim();
        return combined.isEmpty() ? "Участник" : combined;
    }

    private void showTimingPage() {
        currentTab = "timing";
        base("Веб-тайминг");
        String server = cleanUrl(prefs.getString("server_url", ""));
        String eventId = prefs.getString("event_id", "");
        if (server.isEmpty() || eventId.isEmpty()) {
            LinearLayout c = card();
            c.addView(text("Мероприятие не подключено", 17, true));
            c.addView(muted("Выберите мероприятие или подключитесь по уникальной ссылке."));
            btn("Выбрать мероприятие", v -> showEventsPage());
            bottomMenu();
            return;
        }
        LinearLayout info = card();
        info.addView(text("Тайминг этапов", 18, true));
        info.addView(muted("Открывается отдельная страница веб-тайминга. Время синхронизируется с сервером, а записи судьи хранятся локально в телефоне до выгрузки."));
        String token = prefs.getString("organizer_token", "");
        if (!token.isEmpty()) secondaryBtn("Загрузить ссылки этапов", v -> fetchTimingLinks());
        String direct = prefs.getString("timing_url", server + "/timing-lite/" + eventId + "?token=" + prefs.getString("event_token", ""));
        btn("Открыть общий веб-тайминг", v -> openWeb(direct));
        try {
            JSONArray links = new JSONArray(prefs.getString("timing_links_json", "[]"));
            for (int i = 0; i < links.length(); i++) {
                JSONObject l = links.getJSONObject(i);
                final String url = l.optString("url");
                secondaryBtn(l.optString("title", "Этап"), v -> openWeb(url));
            }
        } catch (Exception ignored) {}
        bottomMenu();
    }

    private void showPlacementPage() {
        currentTab = "placement";
        base("Постановка КП");
        LinearLayout c = card();
        c.addView(text("Постановка контрольных пунктов", 18, true));
        c.addView(muted("Это отдельный режим для постановщика. Можно загрузить список КП, работать офлайн и выгрузить координаты позже."));
        btn("Загрузить список КП", v -> fetchEventBundle());
        btn("Начать постановку КП", v -> showPlacementStart());
        secondaryBtn("Список КП", v -> showCpChecklist());
        secondaryBtn("Журнал постановки", v -> showLocalPlacements());
        warnBtn("Выгрузить постановку на сервер (" + db.unsyncedCount() + ")", v -> syncPlacements());
        bottomMenu();
    }

    private void showSettingsPage() {
        currentTab = "settings";
        base("Ещё");
        String server = cleanUrl(prefs.getString("server_url", ""));
        String eventId = prefs.getString("event_id", "");
        LinearLayout c = card();
        c.addView(text("Ссылки и настройки", 18, true));
        c.addView(muted("Веб-панель оставляем для ноутбука и iPhone. Основная работа тайминга на Android — через встроенный экран веб-тайминга."));
        if (!server.isEmpty() && !eventId.isEmpty()) {
            secondaryBtn("Открыть веб-панель", v -> openWeb(server + "/admin"));
            secondaryBtn("Открыть карточку мероприятия", v -> openWeb(server + "/event/" + eventId));
            secondaryBtn("Открыть live", v -> openWeb(server + "/public/" + eventId));
            secondaryBtn("Показать QR события", v -> showEventQr());
        }
        secondaryBtn("Подключить другое мероприятие", v -> showEventsPage());
        warnBtn("Выйти из организатора", v -> {
            prefs.edit().remove("organizer_token").remove("organizer_events_json").remove("event_id").remove("event_name").remove("event_token").remove("timing_url").remove("judge_direct_timing_url").apply();
            showLoginPage();
        });
        bottomMenu();
    }

    private void showEventForm() {
        base("Соревнование");
        EditText server = input(DEFAULT_SERVER_URL);
        server.setText(prefs.getString("server_url", DEFAULT_SERVER_URL));
        EditText eventName = input("Название соревнования");
        eventName.setText(prefs.getString("event_name", "Тестовое соревнование"));
        EditText eventId = input("event_id, можно оставить пустым");
        eventId.setText(prefs.getString("event_id", ""));
        EditText token = input("event_token, если подключаетесь к существующему");
        token.setText(prefs.getString("event_token", ""));
        EditText finish = input("Финишный КП");
        finish.setText(prefs.getString("finish_cp_id", "FINISH"));

        root.addView(server);
        root.addView(eventName);
        root.addView(eventId);
        root.addView(token);
        root.addView(finish);

        btn("Сохранить подключение локально", v -> {
            prefs.edit()
                    .putString("server_url", cleanUrl(server.getText().toString()))
                    .putString("event_id", eventId.getText().toString().trim())
                    .putString("event_name", eventName.getText().toString().trim())
                    .putString("event_token", token.getText().toString().trim())
                    .putString("finish_cp_id", finish.getText().toString().trim().isEmpty() ? "FINISH" : finish.getText().toString().trim())
                    .apply();
            toast("Сохранено локально");
            showHome();
        });

        btn("Создать / обновить на сервере", v -> {
            try {
                String organizerToken = prefs.getString("organizer_token", "");
                if (organizerToken.isEmpty()) {
                    toast("Сначала войдите как организатор");
                    return;
                }
                JSONObject data = new JSONObject();
                data.put("event_name", eventName.getText().toString().trim());
                if (!eventId.getText().toString().trim().isEmpty()) data.put("event_id", eventId.getText().toString().trim());
                data.put("server_url", cleanUrl(server.getText().toString().trim()));
                data.put("start_mode", "SELF_START");
                data.put("finish_cp_id", finish.getText().toString().trim().isEmpty() ? "FINISH" : finish.getText().toString().trim());
                data.put("organizer_token", organizerToken);
                postJson(cleanUrl(server.getText().toString()) + "/api/organizer/mobile/events/create", data, obj -> runOnUiThread(() -> {
                    try {
                        JSONObject e = obj.getJSONObject("event");
                        JSONObject qr = obj.getJSONObject("event_qr");
                        prefs.edit()
                                .putString("server_url", cleanUrl(server.getText().toString()))
                                .putString("event_id", e.optString("event_id"))
                                .putString("event_name", e.optString("event_name"))
                                .putString("event_token", e.optString("event_token"))
                                .putString("finish_cp_id", e.optString("finish_cp_id", "FINISH"))
                                .putString("event_qr", qr.toString())
                                .apply();
                        toast("Соревнование сохранено на сервере");
                        fetchEventBundle();
                    } catch (Exception ex) {
                        toast(ex.getMessage());
                    }
                }));
            } catch (Exception e) {
                toast(e.getMessage());
            }
        });

        btn("Назад", v -> showHome());
    }

    private void fetchEventBundle() { fetchEventBundle("CP"); }

    private void fetchEventBundle(String destination) {
        if (prefs.getString("event_id", "").isEmpty()) {
            toast("Сначала подключите соревнование");
            showEventForm();
            return;
        }
        String url = apiBase() + "?token=" + enc(prefs.getString("event_token", ""));
        getJson(url, obj -> runOnUiThread(() -> {
            try {
                JSONObject event = obj.getJSONObject("event");
                JSONArray cps = obj.optJSONArray("control_points");
                JSONArray courses = obj.optJSONArray("courses");
                JSONArray courseControls = obj.optJSONArray("course_controls");
                JSONArray groupSettings = obj.optJSONArray("group_course_settings");
                prefs.edit()
                        .putString("event_name", event.optString("event_name", prefs.getString("event_name", "")))
                        .putString("finish_cp_id", event.optString("finish_cp_id", prefs.getString("finish_cp_id", "FINISH")))
                        .putString("control_points_json", cps == null ? "[]" : cps.toString())
                        .putString("courses_json", courses == null ? "[]" : courses.toString())
                        .putString("course_controls_json", courseControls == null ? "[]" : courseControls.toString())
                        .putString("group_course_settings_json", groupSettings == null ? "[]" : groupSettings.toString())
                        .putString("last_bundle_sync", isoNow())
                        .apply();
                toast("Структура мероприятия обновлена");
                if ("COURSES".equals(destination)) showCoursesPage();
                else if ("STRUCTURE".equals(destination)) showStructurePage();
                else showCpChecklist();
            } catch (Exception e) {
                toast(e.getMessage());
            }
        }));
    }

    private void showStructurePage() {
        base("Дистанции и КП");
        LinearLayout intro = card();
        intro.addView(text(prefs.getString("event_name", "Мероприятие"), 19, true));
        intro.addView(muted("Создайте контрольные пункты, соберите из них дистанции и задайте порядок прохождения."));
        btn("Обновить структуру", v -> fetchEventBundle("STRUCTURE"));
        btn("Контрольные пункты", v -> showCpChecklist());
        btn("Дистанции", v -> showCoursesPage());
        secondaryBtn("Группы и дистанции", v -> showGroupAssignmentsPage());
        secondaryBtn("Стартовый протокол", v -> showStartProtocolPage());
        secondaryBtn("Назад к мероприятию", v -> showEventMenuPage());
        bottomMenu();
    }

    private void showCoursesPage() {
        base("Дистанции");
        LinearLayout tools = card();
        tools.addView(text("Дистанции мероприятия", 19, true));
        tools.addView(muted("Поддерживаются заданное направление и дистанции по выбору с баллами и штрафом за опоздание."));
        btn("Создать дистанцию", v -> showCreateCoursePage());
        secondaryBtn("Обновить", v -> fetchEventBundle("COURSES"));
        try {
            JSONArray courses = new JSONArray(prefs.getString("courses_json", "[]"));
            JSONArray controls = new JSONArray(prefs.getString("course_controls_json", "[]"));
            if (courses.length() == 0) {
                LinearLayout empty = card();
                empty.addView(text("Нет дистанций", 17, true));
                empty.addView(muted("Создайте первую дистанцию и добавьте в неё КП."));
            }
            for (int i = 0; i < courses.length(); i++) {
                JSONObject course = courses.getJSONObject(i);
                int count = 0;
                for (int j = 0; j < controls.length(); j++) if (course.optString("course_id").equals(controls.getJSONObject(j).optString("course_id"))) count++;
                LinearLayout row = card();
                row.addView(text(course.optString("course_name", "Дистанция"), 18, true));
                String type = "CHOICE".equals(course.optString("course_type", "ORDERED")) ? "По выбору" : "Заданное направление";
                row.addView(muted(type + " · " + count + " КП · Финиш: " + course.optString("finish_cp_id", "не назначен")));
                final JSONObject selected = course;
                Button open = new Button(this);
                open.setText("Открыть дистанцию");
                open.setAllCaps(false);
                open.setTextColor(Color.WHITE);
                open.setBackground(bg(C_PRIMARY, 14));
                open.setOnClickListener(v -> showCourseDetailPage(selected));
                row.addView(open);
            }
        } catch (Exception e) { toast(e.getMessage()); }
        secondaryBtn("Назад", v -> showStructurePage());
        bottomMenu();
    }

    private void showCreateCoursePage() {
        base("Новая дистанция");
        LinearLayout form = card();
        EditText name = input("Название, например М14");
        EditText date = input("Дата YYYY-MM-DD");
        EditText time = input("Время старта HH:MM");
        EditText finish = input("Финишный КП, например FINISH");
        EditText maxMinutes = input("Контрольное время, минут");
        maxMinutes.setInputType(InputType.TYPE_CLASS_NUMBER);
        maxMinutes.setText("120");
        Spinner courseType = new Spinner(this);
        courseType.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item,
                new String[]{"Заданное направление", "По выбору"}));
        Spinner choiceMode = new Spinner(this);
        choiceMode.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item,
                new String[]{"Заданное количество КП — на скорость", "Все КП — за контрольное время"}));
        EditText targetCount = input("Сколько КП нужно собрать"); targetCount.setInputType(InputType.TYPE_CLASS_NUMBER);
        EditText defaultScore = input("Баллы за каждый КП по умолчанию"); defaultScore.setInputType(InputType.TYPE_CLASS_NUMBER); defaultScore.setText("1");
        EditText latePenalty = input("Штраф за начатую минуту опоздания, баллов"); latePenalty.setInputType(InputType.TYPE_CLASS_NUMBER); latePenalty.setText("0");
        form.addView(name); form.addView(date); form.addView(time); form.addView(finish); form.addView(maxMinutes);
        form.addView(text("Формат дистанции", 15, true)); form.addView(courseType); form.addView(choiceMode); form.addView(targetCount); form.addView(defaultScore); form.addView(latePenalty);
        btn("Создать", v -> {
            if (name.getText().toString().trim().isEmpty()) { toast("Введите название дистанции"); return; }
            try {
                JSONObject data = new JSONObject();
                data.put("organizer_token", prefs.getString("organizer_token", ""));
                data.put("event_id", prefs.getString("event_id", ""));
                data.put("course_name", name.getText().toString().trim());
                data.put("session_date", date.getText().toString().trim());
                data.put("session_time", time.getText().toString().trim());
                data.put("finish_cp_id", finish.getText().toString().trim());
                int minutes = Integer.parseInt(maxMinutes.getText().toString().trim().isEmpty() ? "0" : maxMinutes.getText().toString().trim());
                data.put("max_course_time_sec", minutes > 0 ? minutes * 60 : "");
                boolean choice = courseType.getSelectedItemPosition() == 1;
                data.put("course_type", choice ? "CHOICE" : "ORDERED");
                data.put("choice_mode", choiceMode.getSelectedItemPosition() == 1 ? "ALL_CONTROLS" : "TARGET_COUNT");
                data.put("target_control_count", targetCount.getText().toString().trim());
                data.put("default_control_score", defaultScore.getText().toString().trim());
                data.put("late_penalty_per_started_minute", latePenalty.getText().toString().trim());
                postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/courses/save", data,
                        obj -> runOnUiThread(() -> { toast("Дистанция создана"); fetchEventBundle("COURSES"); }));
            } catch (Exception e) { toast(e.getMessage()); }
        });
        secondaryBtn("Отмена", v -> showCoursesPage());
    }

    private void showCourseDetailPage(JSONObject course) {
        base(course.optString("course_name", "Дистанция"));
        String courseId = course.optString("course_id", "");
        LinearLayout params = card();
        params.addView(text(course.optString("course_name", "Дистанция"), 19, true));
        params.addView(muted("Код: " + courseId));
        params.addView(muted("Финиш: " + course.optString("finish_cp_id", "не назначен")));
        if ("CHOICE".equals(course.optString("course_type", "ORDERED"))) {
            String task = "ALL_CONTROLS".equals(course.optString("choice_mode")) ? "собрать все КП" : "собрать " + course.optInt("target_control_count") + " КП";
            params.addView(muted("По выбору: " + task + " · штраф " + course.optInt("late_penalty_per_started_minute") + " балл./мин"));
        } else params.addView(muted("Заданное направление: строгий порядок КП"));
        try {
            JSONArray controls = new JSONArray(prefs.getString("course_controls_json", "[]"));
            int shown = 0;
            for (int i = 0; i < controls.length(); i++) {
                JSONObject control = controls.getJSONObject(i);
                if (!courseId.equals(control.optString("course_id"))) continue;
                shown++;
                LinearLayout row = card();
                row.addView(text(control.optInt("sequence", shown) + ". КП " + control.optString("cp_id"), 17, true));
                int score = control.has("score_points") && !control.isNull("score_points") ? control.optInt("score_points") : course.optInt("default_control_score", 1);
                row.addView(muted(control.optInt("is_finish", 0) == 1 ? "Финиш дистанции" : control.optString("cp_name", "") + " · " + score + " балл."));
            }
            if (shown == 0) params.addView(muted("КП ещё не добавлены"));
        } catch (Exception e) { toast(e.getMessage()); }
        btn("Добавить следующий КП", v -> showAddCourseControlPage(course));
        secondaryBtn("Назад к дистанциям", v -> showCoursesPage());
    }

    private void showAddCourseControlPage(JSONObject course) {
        base("Добавить КП");
        LinearLayout form = card();
        EditText cp = input("Номер КП, например 31");
        CheckBox finish = new CheckBox(this);
        finish.setText("Завершает дистанцию");
        EditText score = input("Стоимость КП, баллов (пусто = по умолчанию)"); score.setInputType(InputType.TYPE_CLASS_NUMBER);
        form.addView(cp); form.addView(score); form.addView(finish);
        btn("Добавить", v -> {
            String cpId = cp.getText().toString().trim();
            if (cpId.isEmpty()) { toast("Введите номер КП"); return; }
            try {
                JSONObject data = new JSONObject();
                data.put("organizer_token", prefs.getString("organizer_token", ""));
                data.put("event_id", prefs.getString("event_id", ""));
                data.put("course_id", course.optString("course_id", ""));
                data.put("cp_id", cpId);
                data.put("is_finish", finish.isChecked() ? "1" : "0");
                data.put("score_points", score.getText().toString().trim());
                postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/courses/control/add", data,
                        obj -> runOnUiThread(() -> { toast("КП добавлен"); fetchEventBundle("COURSES"); }));
            } catch (Exception e) { toast(e.getMessage()); }
        });
        secondaryBtn("Отмена", v -> showCourseDetailPage(course));
    }

    private void showGroupAssignmentsPage() {
        base("Группы и дистанции");
        LinearLayout info = card();
        info.addView(text("Назначение дистанции группе", 19, true));
        info.addView(muted("Все участники выбранной группы получат указанную дистанцию."));
        EditText group = input("Название группы");
        EditText course = input("Код дистанции");
        info.addView(group); info.addView(course);
        btn("Назначить", v -> {
            String groupName = group.getText().toString().trim();
            String courseId = course.getText().toString().trim();
            if (groupName.isEmpty() || courseId.isEmpty()) { toast("Введите группу и код дистанции"); return; }
            try {
                JSONObject data = new JSONObject();
                data.put("organizer_token", prefs.getString("organizer_token", ""));
                data.put("event_id", prefs.getString("event_id", ""));
                data.put("group_name", groupName);
                data.put("course_id", courseId);
                postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/groups/course", data,
                        obj -> runOnUiThread(() -> {
                            toast("Дистанция назначена участникам: " + obj.optInt("updated_participants", 0));
                            prefs.edit().remove("organizer_participants_json").apply();
                            fetchEventBundle("STRUCTURE");
                        }));
            } catch (Exception e) { toast(e.getMessage()); }
        });
        try {
            JSONArray settings = new JSONArray(prefs.getString("group_course_settings_json", "[]"));
            if (settings.length() > 0) {
                LinearLayout current = card();
                current.addView(text("Текущие назначения", 17, true));
                for (int i = 0; i < settings.length(); i++) {
                    JSONObject setting = settings.getJSONObject(i);
                    current.addView(muted(setting.optString("group_name") + " → " + setting.optString("course_id")));
                }
            }
        } catch (Exception ignored) {}
        secondaryBtn("Назад", v -> showStructurePage());
    }

    private void showStartProtocolPage() {
        base("Стартовый протокол");
        LinearLayout form = card();
        form.addView(text("Параметры старта", 19, true));
        form.addView(muted("Время задаётся в ISO-формате с часовым поясом, например 2026-08-12T10:00:00+07:00."));
        EditText startAt = input("Первый старт");
        EditText interval = input("Интервал, секунд");
        interval.setInputType(InputType.TYPE_CLASS_NUMBER);
        interval.setText("60");
        form.addView(startAt); form.addView(interval);
        int eligible = countEligibleParticipants();
        form.addView(text("Будет включено участников: " + eligible, 16, true));
        btn("Сформировать протокол", v -> generateStartProtocol(startAt.getText().toString().trim(), interval.getText().toString().trim()));
        secondaryBtn("Обновить участников", v -> { prefs.edit().remove("organizer_participants_json").apply(); fetchParticipants(); });
        secondaryBtn("Назад", v -> showStructurePage());
    }

    private int countEligibleParticipants() {
        int count = 0;
        try {
            JSONArray participants = new JSONArray(prefs.getString("organizer_participants_json", "[]"));
            for (int i = 0; i < participants.length(); i++) {
                JSONObject p = participants.getJSONObject(i);
                String status = p.optString("status", "REGISTERED");
                boolean terminal = "DNF".equals(status) || "DSQ".equals(status) || "BLOCKED".equals(status) || "FINISHED".equals(status);
                boolean started = !p.optString("actual_start_time", "").isEmpty() || !p.optString("first_mark_time", "").isEmpty();
                if (!terminal && !started) count++;
            }
        } catch (Exception ignored) {}
        return count;
    }

    private void generateStartProtocol(String firstStart, String intervalText) {
        if (firstStart.isEmpty()) { toast("Введите время первого старта"); return; }
        try {
            int seconds = Integer.parseInt(intervalText.isEmpty() ? "60" : intervalText);
            JSONArray ids = new JSONArray();
            JSONArray participants = new JSONArray(prefs.getString("organizer_participants_json", "[]"));
            for (int i = 0; i < participants.length(); i++) {
                JSONObject p = participants.getJSONObject(i);
                String status = p.optString("status", "REGISTERED");
                boolean terminal = "DNF".equals(status) || "DSQ".equals(status) || "BLOCKED".equals(status) || "FINISHED".equals(status);
                boolean started = !p.optString("actual_start_time", "").isEmpty() || !p.optString("first_mark_time", "").isEmpty();
                if (!terminal && !started) ids.put(p.optString("participant_id"));
            }
            if (ids.length() == 0) { toast("Нет участников для протокола. Сначала обновите список."); return; }
            JSONObject data = new JSONObject();
            data.put("organizer_token", prefs.getString("organizer_token", ""));
            data.put("event_id", prefs.getString("event_id", ""));
            data.put("participant_ids", ids);
            data.put("start_at", firstStart);
            data.put("interval_seconds", seconds);
            postJson(cleanUrl(prefs.getString("server_url", DEFAULT_SERVER_URL)) + "/api/organizer/mobile/start-protocol/generate", data,
                    obj -> runOnUiThread(() -> {
                        toast("Протокол сохранён для " + obj.optInt("updated", 0) + " участников");
                        prefs.edit().remove("organizer_participants_json").apply();
                        fetchParticipants();
                    }));
        } catch (Exception e) { toast(e.getMessage()); }
    }

    private void showCpChecklist() {
        base("КП к постановке");
        LinearLayout info = card();
        info.addView(text("Локальный список КП", 18, true));
        info.addView(muted("Список можно загрузить перед выездом и дальше работать без связи. Нажмите на КП, чтобы сразу открыть постановку."));

        String cpsText = prefs.getString("control_points_json", "[]");
        try {
            JSONArray cps = new JSONArray(cpsText);
            if (cps.length() == 0) {
                LinearLayout empty = card();
                empty.addView(text("Список КП пуст", 17, true));
                empty.addView(muted("Можно ставить КП вручную или сканировать QR/NFC из физического комплекта."));
            }
            for (int i = 0; i < cps.length(); i++) {
                JSONObject cp = cps.getJSONObject(i);
                String cpId = cp.optString("cp_id");
                boolean localPlaced = db.hasPlacementFor(prefs.getString("event_id", ""), cpId);
                boolean serverPlaced = cp.has("lat") && !cp.isNull("lat") && cp.has("lon") && !cp.isNull("lon");

                LinearLayout c = card();
                c.addView(text("КП " + cpId + " — " + cp.optString("cp_name", "КП-" + cpId), 18, true));
                c.addView(muted("Локально: " + (localPlaced ? "поставлен" : "не поставлен") + " · Сервер: " + (serverPlaced ? "координаты есть" : "координат нет")));
                Button open = new Button(this);
                open.setText(localPlaced ? "Обновить координаты КП " + cpId : "Поставить КП " + cpId);
                open.setAllCaps(false);
                open.setTextColor(Color.WHITE);
                open.setTypeface(Typeface.DEFAULT_BOLD);
                open.setBackground(bg(localPlaced ? C_WARN : C_PRIMARY, 14));
                open.setOnClickListener(v -> showPlacementForCp(cpId, "CHECKLIST"));
                c.addView(open);
            }
        } catch (Exception e) {
            LinearLayout err = card();
            err.addView(text("Ошибка чтения списка КП", 17, true));
            err.addView(muted(e.getMessage()));
        }
        btn("Обновить список с сервера", v -> fetchEventBundle());
        secondaryBtn("Постановка сканированием QR/NFC", v -> showPlacementStart());
        warnBtn("Выгрузить локальные координаты", v -> syncPlacements());
        secondaryBtn("Назад", v -> showHome());
    }

    private void showPlacementStart() {
        if (prefs.getString("event_id", "").isEmpty()) {
            toast("Сначала подключите соревнование");
            showEventForm();
            return;
        }
        base("Постановка КП");

        LinearLayout guide = card();
        guide.addView(text("Сценарий на местности", 18, true));
        guide.addView(muted("Подойдите к месту КП, дождитесь GPS, отсканируйте QR/NFC физического КП и сохраните текущие координаты. Интернет не требуется."));

        btn("Сканировать QR КП", v -> startQrScan("CP_PLACE", "QR физического КП"));
        secondaryBtn("Считать NFC КП", v -> toast("Приложите телефон к NFC-метке КП. Экран должен оставаться открытым."));

        LinearLayout manualCard = card();
        manualCard.addView(text("Или введите номер КП вручную", 17, true));
        EditText manual = input("Номер КП, например 31");
        manualCard.addView(manual);
        Button open = new Button(this);
        open.setText("Открыть постановку КП");
        open.setAllCaps(false);
        open.setTextColor(Color.WHITE);
        open.setTypeface(Typeface.DEFAULT_BOLD);
        open.setBackground(bg(C_PRIMARY, 14));
        open.setOnClickListener(v -> {
            String cp = manual.getText().toString().trim();
            if (cp.isEmpty()) toast("Введите номер КП");
            else showPlacementForCp(cp, "MANUAL");
        });
        manualCard.addView(open);

        secondaryBtn("Открыть список КП", v -> showCpChecklist());
        secondaryBtn("Журнал постановки", v -> showLocalPlacements());
        secondaryBtn("Назад", v -> showHome());
    }

    private void showPlacementForCp(String cpId, String source) {
        base("КП " + cpId);
        Location loc = lastLocation();

        LinearLayout coord = card();
        coord.addView(text("Текущая GPS-точка", 18, true));
        if (loc == null) {
            coord.addView(text("Координаты пока не получены", 16, true));
            coord.addView(muted("Включите геолокацию, выйдите на открытое место и нажмите «Обновить координаты»."));
        } else {
            float acc = loc.hasAccuracy() ? loc.getAccuracy() : 0;
            coord.addView(text(String.format(Locale.US, "%.7f, %.7f", loc.getLatitude(), loc.getLongitude()), 19, true));
            coord.addView(pill(String.format(Locale.US, "Точность ±%.1f м", acc), acc > 25 ? C_WARN : C_OK));
            coord.addView(muted("Время GPS: " + new SimpleDateFormat("HH:mm:ss", Locale.US).format(new Date(loc.getTime()))));
        }

        JSONObject existing = db.latestPlacement(prefs.getString("event_id", ""), cpId);
        if (existing != null) {
            LinearLayout old = card();
            old.addView(text("Уже сохранено ранее", 17, true));
            old.addView(muted(existing.optString("placed_at") + " · " + existing.optString("sync_status")));
        }

        LinearLayout form = card();
        form.addView(text("Данные КП", 18, true));
        EditText name = input("Название КП");
        name.setText(db.nameForCp(prefs.getString("event_id", ""), cpId, "КП-" + cpId));
        EditText radius = input("Радиус допуска, м");
        radius.setText(db.radiusForCp(prefs.getString("event_id", ""), cpId, "35"));
        radius.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        CheckBox finish = new CheckBox(this);
        finish.setText("Это финишный КП");
        finish.setChecked(cpId.equalsIgnoreCase(prefs.getString("finish_cp_id", "FINISH")));
        form.addView(name);
        form.addView(radius);
        form.addView(finish);

        secondaryBtn("Обновить координаты", v -> showPlacementForCp(cpId, source));
        btn("Сохранить текущие координаты КП", v -> savePlacementLocal(cpId, name, radius, finish, source));
        secondaryBtn("Назад к постановке", v -> showPlacementStart());
    }

    private void savePlacementLocal(String cpId, EditText name, EditText radius, CheckBox finish, String source) {
        try {
            Location loc = lastLocation();
            if (loc == null) {
                toast("Нет координат. Проверьте GPS.");
                return;
            }
            JSONObject data = new JSONObject();
            data.put("local_id", UUID.randomUUID().toString());
            data.put("event_id", prefs.getString("event_id", ""));
            data.put("event_token", prefs.getString("event_token", ""));
            data.put("cp_id", cpId);
            data.put("cp_name", name.getText().toString().trim().isEmpty() ? "КП-" + cpId : name.getText().toString().trim());
            data.put("lat", loc.getLatitude());
            data.put("lon", loc.getLongitude());
            data.put("radius_m", Double.parseDouble(radius.getText().toString().trim().replace(',', '.')));
            data.put("is_finish", finish.isChecked());
            data.put("placement_accuracy_m", loc.hasAccuracy() ? loc.getAccuracy() : JSONObject.NULL);
            data.put("placed_at", isoNow());
            data.put("placed_by_device", deviceId());
            data.put("placement_source", source);
            data.put("sync_status", "PENDING");

            db.upsertPlacement(data);
            toast("Координаты сохранены на телефоне");
            syncPlacementsSilent();
            showPlacementSaved(cpId, loc.getLatitude(), loc.getLongitude(), loc.hasAccuracy() ? loc.getAccuracy() : 0);
        } catch (Exception e) {
            toast("Проверьте данные: " + e.getMessage());
        }
    }

    private void showPlacementSaved(String cpId, double lat, double lon, double acc) {
        base("КП сохранён");
        LinearLayout ok = card();
        ok.addView(text("Координаты КП " + cpId + " сохранены локально", 19, true));
        ok.addView(text(String.format(Locale.US, "%.7f, %.7f", lat, lon), 18, true));
        ok.addView(pill(String.format(Locale.US, "Точность постановки ±%.1f м", acc), acc > 25 ? C_WARN : C_OK));
        ok.addView(muted("Если интернет есть, приложение попробует выгрузить координаты само. Если связи нет — они останутся на телефоне до синхронизации."));
        btn("Поставить следующий КП", v -> showPlacementStart());
        warnBtn("Выгрузить сейчас", v -> syncPlacements());
        secondaryBtn("Журнал постановки", v -> showLocalPlacements());
        secondaryBtn("На главный экран", v -> showHome());
    }

    private void showLocalPlacements() {
        base("Журнал постановки");
        LinearLayout log = card();
        log.addView(text("Локальные координаты КП", 18, true));
        log.addView(muted(db.allPlacementsText()));
        warnBtn("Выгрузить на сервер", v -> syncPlacements());
        secondaryBtn("Очистить только выгруженные", v -> { db.clearSynced(); showLocalPlacements(); });
        secondaryBtn("Назад", v -> showHome());
    }

    private void syncPlacements() {
        syncPlacementsInternal(true);
    }

    private void syncPlacementsSilent() {
        syncPlacementsInternal(false);
    }

    private void syncPlacementsInternal(boolean visible) {
        JSONArray arr = db.unsyncedPlacements();
        if (arr.length() == 0) {
            if (visible) toast("Нет невыгруженных постановок");
            return;
        }
        new Thread(() -> {
            int ok = 0;
            String lastError = "";
            for (int i = 0; i < arr.length(); i++) {
                try {
                    JSONObject item = arr.getJSONObject(i);
                    String eventId = item.optString("event_id", prefs.getString("event_id", ""));
                    String token = item.optString("event_token", prefs.getString("event_token", ""));
                    String serverUrl = cleanUrl(prefs.getString("server_url", ""));
                    if (serverUrl.isEmpty() || eventId.isEmpty()) throw new Exception("Не задан сервер или event_id");
                    JSONObject payload = new JSONObject(item.toString());
                    payload.put("event_token", token);
                    JSONObject result = new JSONObject(http("POST", serverUrl + "/api/events/" + eventId + "/control-points", payload.toString()));
                    if (result.optBoolean("ok")) {
                        db.markPlacementSynced(item.getString("local_id"), result.toString());
                        ok++;
                    } else {
                        lastError = result.toString();
                    }
                } catch (Exception e) {
                    lastError = e.getMessage();
                }
            }
            final int okFinal = ok;
            final String err = lastError;
            runOnUiThread(() -> {
                if (visible) toast("Выгружено: " + okFinal + " из " + arr.length() + (err.isEmpty() ? "" : "\nОшибка: " + err));
                showHome();
            });
        }).start();
    }

    private void showKitCpForm() {
        base("Комплект QR/NFC КП");
        root.addView(text("Экран для подготовки многоразового физического комплекта. QR/NFC содержит только номер КП, без координат.", 16, false));
        EditText cpId = input("Номер КП, например 31 или FINISH");
        EditText name = input("Название, необязательно");
        root.addView(cpId);
        root.addView(name);
        btn("Показать QR/NFC payload", v -> {
            String id = cpId.getText().toString().trim();
            if (id.isEmpty()) toast("Введите номер КП");
            else showKitCpPayload(id, name.getText().toString().trim());
        });
        btn("Добавить код КП в список соревнования", v -> saveCpCodeOnly(cpId, name));
        btn("Назад", v -> showHome());
    }

    private void showKitCpPayload(String cpId, String name) {
        try {
            base("КП " + cpId);
            JSONObject qr = new JSONObject();
            qr.put("type", "cp_mark");
            qr.put("qr_version", 2);
            qr.put("cp_id", cpId);
            JSONObject nfc = new JSONObject();
            nfc.put("type", "cp_mark");
            nfc.put("tag_version", 3);
            nfc.put("cp_id", cpId);
            root.addView(text("Многоразовый QR:", 16, true));
            root.addView(text(qr.toString(), 13, false));
            ImageView image = new ImageView(this);
            image.setImageBitmap(makeQr(qr.toString(), 780));
            root.addView(image);
            root.addView(text("Многоразовая NFC-метка:", 16, true));
            root.addView(text(nfc.toString(), 13, false));
            btn("Записать NFC", v -> {
                pendingNfcPayload = nfc.toString();
                toast("Приложите телефон к NFC-метке");
                showHome();
            });
            btn("Назад", v -> showKitCpForm());
        } catch (Exception e) {
            toast(e.getMessage());
        }
    }

    private void saveCpCodeOnly(EditText cpId, EditText name) {
        try {
            if (prefs.getString("event_id", "").isEmpty()) {
                toast("Сначала выберите соревнование");
                return;
            }
            String id = cpId.getText().toString().trim();
            if (id.isEmpty()) {
                toast("Введите номер КП");
                return;
            }
            JSONObject data = new JSONObject();
            data.put("local_id", UUID.randomUUID().toString());
            data.put("event_id", prefs.getString("event_id", ""));
            data.put("event_token", prefs.getString("event_token", ""));
            data.put("cp_id", id);
            data.put("cp_name", name.getText().toString().trim().isEmpty() ? "КП-" + id : name.getText().toString().trim());
            data.put("radius_m", 35);
            data.put("placement_source", "KIT_CODE_ONLY");
            data.put("placed_by_device", deviceId());
            data.put("placed_at", isoNow());
            data.put("sync_status", "PENDING");
            db.upsertPlacement(data);
            toast("Код КП сохранён локально. Координаты можно присвоить позже.");
            syncPlacementsSilent();
            showKitCpPayload(id, name.getText().toString().trim());
        } catch (Exception e) {
            toast(e.getMessage());
        }
    }

    private void showEventQr() {
        base("QR соревнования");
        String qr = prefs.getString("event_qr", "");
        if (qr.isEmpty()) {
            try {
                JSONObject o = new JSONObject();
                o.put("type", "event_connect");
                o.put("event_id", prefs.getString("event_id", ""));
                o.put("event_name", prefs.getString("event_name", ""));
                o.put("server_url", prefs.getString("server_url", ""));
                o.put("event_token", prefs.getString("event_token", ""));
                qr = o.toString();
            } catch (Exception ignored) {}
        }
        root.addView(text(qr, 13, false));
        ImageView image = new ImageView(this);
        image.setImageBitmap(makeQr(qr, 780));
        root.addView(image);
        btn("Назад", v -> showHome());
    }

    private void showAdminInfo() {
        base("Панель секретариата");
        String url = prefs.getString("server_url", DEFAULT_SERVER_URL) + "/admin";
        root.addView(text(url, 18, true));
        root.addView(text("Этот адрес открывается в браузере. Постановщик может работать офлайн, а после связи выгрузить координаты через кнопку синхронизации.", 16, false));
        btn("Назад", v -> showHome());
    }

    private void migrateDefaultServer() {
        String saved = prefs.getString("server_url", "");
        if (saved.isEmpty() || "http://127.0.0.1:8080".equals(saved) || "http://localhost:8080".equals(saved)) {
            prefs.edit().putString("server_url", DEFAULT_SERVER_URL).apply();
        }
    }

    private void startQrScan(String mode, String prompt) {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            pendingScanMode = mode;
            pendingScanPrompt = prompt;
            requestPermissions(new String[]{Manifest.permission.CAMERA}, 30);
            return;
        }
        Intent i = new Intent(this, QrScanActivity.class);
        i.putExtra("mode", mode);
        i.putExtra("prompt", prompt);
        startActivityForResult(i, QR_SCAN_REQUEST);
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 20) {
            showHome();
            return;
        }
        if (requestCode == 30 && grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            String m = pendingScanMode.isEmpty() ? "CP_PLACE" : pendingScanMode;
            String p = pendingScanPrompt.isEmpty() ? "QR КП" : pendingScanPrompt;
            pendingScanMode = "";
            pendingScanPrompt = "";
            startQrScan(m, p);
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == CSV_IMPORT_REQUEST) {
            if (resultCode == RESULT_OK && data != null && data.getData() != null) importParticipantCsv(data.getData());
            return;
        }
        if (requestCode != QR_SCAN_REQUEST || data == null) return;
        if (resultCode == RESULT_OK) {
            handleScanPayload(data.getStringExtra("qr_contents"), "QR");
        } else {
            String err = data.getStringExtra("error");
            if (err != null && !err.isEmpty()) toast(err);
        }
    }

    private void handleScanPayload(String raw, String source) {
        try {
            raw = raw == null ? "" : raw.trim();
            if (raw.startsWith("http://") || raw.startsWith("https://")) {
                if (handleOrganizerConnectUrl(raw)) return;
                openWeb(raw);
                return;
            }
            JSONObject o = new JSONObject(raw);
            if ("event_connect".equals(o.optString("type")) || "organizer_event_connect".equals(o.optString("type"))) {
                prefs.edit()
                        .putString("event_id", o.optString("event_id"))
                        .putString("event_name", o.optString("event_name"))
                        .putString("server_url", cleanUrl(o.optString("server_url")))
                        .putString("event_token", o.optString("event_token"))
                        .putString("event_qr", o.toString())
                        .putString("timing_url", o.optString("timing_url"))
                        .apply();
                toast("Событие подключено");
                if (o.optBoolean("judge_mode") || "stage_judge_connect".equals(o.optString("type"))) {
                    prefs.edit().putString("judge_direct_timing_url", o.optString("timing_url")).apply();
                    openWeb(o.optString("timing_url"));
                    return;
                }
                fetchEventBundle();
                return;
            }
            if (!"cp_mark".equals(o.optString("type"))) {
                toast("Это не QR/NFC КП");
                return;
            }
            String cpId = o.optString("cp_id");
            if (cpId.isEmpty()) {
                toast("В метке нет cp_id");
                return;
            }
            showPlacementForCp(cpId, source);
        } catch (Exception e) {
            toast("Не удалось прочитать метку: " + e.getMessage());
        }
    }

    private String readNfcPayload(Intent intent) {
        try {
            android.os.Parcelable[] raw = intent.getParcelableArrayExtra(NfcAdapter.EXTRA_NDEF_MESSAGES);
            if (raw != null && raw.length > 0) {
                NdefMessage msg = (NdefMessage) raw[0];
                for (NdefRecord rec : msg.getRecords()) {
                    byte[] data = rec.getPayload();
                    if (data == null || data.length == 0) continue;
                    String s = new String(data, StandardCharsets.UTF_8);
                    if (s.startsWith("{")) return s;
                    if (data.length > 3) {
                        String t = new String(data, 3, data.length - 3, StandardCharsets.UTF_8);
                        if (t.startsWith("{")) return t;
                    }
                }
            }
            Tag tag = intent.getParcelableExtra(NfcAdapter.EXTRA_TAG);
            if (tag != null) {
                Ndef ndef = Ndef.get(tag);
                if (ndef != null) {
                    ndef.connect();
                    NdefMessage msg = ndef.getNdefMessage();
                    ndef.close();
                    if (msg != null) for (NdefRecord rec : msg.getRecords()) {
                        String s = new String(rec.getPayload(), StandardCharsets.UTF_8);
                        if (s.startsWith("{")) return s;
                    }
                }
            }
        } catch (Exception ignored) {}
        return null;
    }

    private boolean writeNfc(Tag tag, String payload) {
        try {
            NdefRecord record = NdefRecord.createMime("application/vnd.mobilemarking.cp+json", payload.getBytes(StandardCharsets.UTF_8));
            NdefMessage msg = new NdefMessage(new NdefRecord[]{record});
            Ndef ndef = Ndef.get(tag);
            if (ndef != null) {
                ndef.connect();
                if (!ndef.isWritable()) {
                    ndef.close();
                    return false;
                }
                if (ndef.getMaxSize() < msg.toByteArray().length) {
                    ndef.close();
                    return false;
                }
                ndef.writeNdefMessage(msg);
                ndef.close();
                return true;
            }
            NdefFormatable fmt = NdefFormatable.get(tag);
            if (fmt != null) {
                fmt.connect();
                fmt.format(msg);
                fmt.close();
                return true;
            }
        } catch (Exception ignored) {}
        return false;
    }

    private Bitmap makeQr(String data, int size) {
        try {
            BitMatrix matrix = new MultiFormatWriter().encode(data, BarcodeFormat.QR_CODE, size, size);
            Bitmap bmp = Bitmap.createBitmap(size, size, Bitmap.Config.RGB_565);
            for (int x = 0; x < size; x++) {
                for (int y = 0; y < size; y++) {
                    bmp.setPixel(x, y, matrix.get(x, y) ? 0xFF000000 : 0xFFFFFFFF);
                }
            }
            return bmp;
        } catch (Exception e) {
            return Bitmap.createBitmap(1, 1, Bitmap.Config.RGB_565);
        }
    }

    private Location lastLocation() {
        try {
            LocationManager lm = (LocationManager) getSystemService(LOCATION_SERVICE);
            Location gps = null;
            Location net = null;
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) gps = lm.getLastKnownLocation(LocationManager.GPS_PROVIDER);
            if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) net = lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER);
            if (gps == null) return net;
            if (net == null) return gps;
            return gps.getTime() > net.getTime() ? gps : net;
        } catch (Exception e) {
            return null;
        }
    }

    private void getJson(String url, JsonCallback cb) {
        new Thread(() -> {
            try {
                cb.done(new JSONObject(http("GET", url, null)));
            } catch (Exception e) {
                runOnUiThread(() -> toast("Сеть: " + e.getMessage()));
            }
        }).start();
    }

    private void postJson(String url, JSONObject data, JsonCallback cb) {
        new Thread(() -> {
            try {
                cb.done(new JSONObject(http("POST", url, data.toString())));
            } catch (Exception e) {
                runOnUiThread(() -> toast("Сеть: " + e.getMessage()));
            }
        }).start();
    }

    private String http(String method, String urlStr, String body) throws Exception {
        URL url = new URL(urlStr);
        HttpURLConnection c = (HttpURLConnection) url.openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(5000);
        c.setReadTimeout(8000);
        c.setRequestProperty("Accept", "application/json");
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            try (OutputStream os = c.getOutputStream()) {
                os.write(body.getBytes(StandardCharsets.UTF_8));
            }
        }
        InputStream is = c.getResponseCode() >= 400 ? c.getErrorStream() : c.getInputStream();
        BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = br.readLine()) != null) sb.append(line);
        return sb.toString();
    }

    private String apiBase() {
        return cleanUrl(prefs.getString("server_url", "")) + "/api/events/" + prefs.getString("event_id", "");
    }

    private String cleanUrl(String s) {
        if (s == null) return "";
        s = s.trim();
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        return s;
    }

    private String enc(String s) {
        try {
            return java.net.URLEncoder.encode(s == null ? "" : s, "UTF-8");
        } catch (Exception e) {
            return "";
        }
    }

    private String deviceId() {
        String id = prefs.getString("device_id", "");
        if (id.isEmpty()) {
            id = UUID.randomUUID().toString();
            prefs.edit().putString("device_id", id).apply();
        }
        return id;
    }

    private String isoNow() {
        SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSXXX", Locale.US);
        return sdf.format(new Date());
    }

    private void toast(String s) {
        Toast.makeText(this, s, Toast.LENGTH_LONG).show();
    }

    interface JsonCallback {
        void done(JSONObject obj) throws Exception;
    }

    static class JudgeDb extends SQLiteOpenHelper {
        JudgeDb(Context c) {
            super(c, "judge_placements.db", null, 1);
        }

        @Override public void onCreate(SQLiteDatabase db) {
            db.execSQL("CREATE TABLE placements(local_id TEXT PRIMARY KEY, event_id TEXT, event_token TEXT, cp_id TEXT, cp_name TEXT, lat REAL, lon REAL, radius_m REAL, is_finish INTEGER, placement_accuracy_m REAL, placed_at TEXT, placed_by_device TEXT, placement_source TEXT, raw_json TEXT, sync_status TEXT, server_response TEXT)");
        }

        @Override public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {}

        void upsertPlacement(JSONObject p) throws Exception {
            SQLiteDatabase d = getWritableDatabase();
            ContentValues v = new ContentValues();
            v.put("local_id", p.getString("local_id"));
            v.put("event_id", p.optString("event_id"));
            v.put("event_token", p.optString("event_token"));
            v.put("cp_id", p.optString("cp_id"));
            v.put("cp_name", p.optString("cp_name"));
            if (p.has("lat") && !p.isNull("lat")) v.put("lat", p.optDouble("lat"));
            if (p.has("lon") && !p.isNull("lon")) v.put("lon", p.optDouble("lon"));
            v.put("radius_m", p.optDouble("radius_m", 35));
            v.put("is_finish", p.optBoolean("is_finish") ? 1 : 0);
            if (p.has("placement_accuracy_m") && !p.isNull("placement_accuracy_m")) v.put("placement_accuracy_m", p.optDouble("placement_accuracy_m"));
            v.put("placed_at", p.optString("placed_at"));
            v.put("placed_by_device", p.optString("placed_by_device"));
            v.put("placement_source", p.optString("placement_source"));
            v.put("raw_json", p.toString());
            v.put("sync_status", p.optString("sync_status", "PENDING"));
            d.insertWithOnConflict("placements", null, v, SQLiteDatabase.CONFLICT_REPLACE);
        }

        JSONArray unsyncedPlacements() {
            JSONArray arr = new JSONArray();
            Cursor c = getReadableDatabase().rawQuery("SELECT raw_json,local_id FROM placements WHERE sync_status!='SYNCED' ORDER BY placed_at", null);
            try {
                while (c.moveToNext()) {
                    JSONObject o = new JSONObject(c.getString(0));
                    if (!o.has("local_id")) o.put("local_id", c.getString(1));
                    arr.put(o);
                }
            } catch (Exception ignored) {
            } finally {
                c.close();
            }
            return arr;
        }

        void markPlacementSynced(String localId, String serverResponse) {
            ContentValues v = new ContentValues();
            v.put("sync_status", "SYNCED");
            v.put("server_response", serverResponse);
            getWritableDatabase().update("placements", v, "local_id=?", new String[]{localId});
        }

        int unsyncedCount() {
            Cursor c = getReadableDatabase().rawQuery("SELECT COUNT(*) FROM placements WHERE sync_status!='SYNCED'", null);
            try {
                return c.moveToFirst() ? c.getInt(0) : 0;
            } finally {
                c.close();
            }
        }

        int totalCount() {
            Cursor c = getReadableDatabase().rawQuery("SELECT COUNT(*) FROM placements", null);
            try {
                return c.moveToFirst() ? c.getInt(0) : 0;
            } finally {
                c.close();
            }
        }

        boolean hasPlacementFor(String eventId, String cpId) {
            Cursor c = getReadableDatabase().rawQuery("SELECT COUNT(*) FROM placements WHERE event_id=? AND cp_id=?", new String[]{eventId, cpId});
            try {
                return c.moveToFirst() && c.getInt(0) > 0;
            } finally {
                c.close();
            }
        }

        JSONObject latestPlacement(String eventId, String cpId) {
            Cursor c = getReadableDatabase().rawQuery("SELECT raw_json,sync_status FROM placements WHERE event_id=? AND cp_id=? ORDER BY placed_at DESC LIMIT 1", new String[]{eventId, cpId});
            try {
                if (c.moveToFirst()) {
                    JSONObject o = new JSONObject(c.getString(0));
                    o.put("sync_status", c.getString(1));
                    return o;
                }
            } catch (Exception ignored) {
            } finally {
                c.close();
            }
            return null;
        }

        String nameForCp(String eventId, String cpId, String fallback) {
            JSONObject o = latestPlacement(eventId, cpId);
            if (o != null && !o.optString("cp_name").isEmpty()) return o.optString("cp_name");
            return fallback;
        }

        String radiusForCp(String eventId, String cpId, String fallback) {
            JSONObject o = latestPlacement(eventId, cpId);
            if (o != null && o.has("radius_m")) return String.valueOf(o.optDouble("radius_m", 35));
            return fallback;
        }

        String allPlacementsText() {
            StringBuilder sb = new StringBuilder();
            Cursor c = getReadableDatabase().rawQuery("SELECT cp_id,lat,lon,placement_accuracy_m,placed_at,sync_status FROM placements ORDER BY placed_at DESC", null);
            try {
                while (c.moveToNext()) {
                    sb.append("КП ").append(c.getString(0))
                            .append(" — ").append(c.getString(4))
                            .append(" — ").append(c.getString(5))
                            .append("\n")
                            .append(String.format(Locale.US, "%.7f, %.7f ±%.1f м", c.getDouble(1), c.getDouble(2), c.getDouble(3)))
                            .append("\n\n");
                }
            } finally {
                c.close();
            }
            return sb.length() == 0 ? "Постановок пока нет" : sb.toString();
        }

        void clearSynced() {
            getWritableDatabase().delete("placements", "sync_status='SYNCED'", null);
        }
    }
}
