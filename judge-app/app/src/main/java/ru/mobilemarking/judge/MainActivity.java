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
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Space;
import android.widget.TextView;
import android.widget.Toast;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.MultiFormatWriter;
import com.google.zxing.common.BitMatrix;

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
import java.util.Date;
import java.util.Locale;
import java.util.UUID;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;

public class MainActivity extends Activity {
    private static final int QR_SCAN_REQUEST = 501;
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

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        setupSystemBars();
        prefs = getSharedPreferences("judge_state", MODE_PRIVATE);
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
                final String baseUrl = savedBase.isEmpty() ? "https://marks.24virtual-tour.ru" : savedBase;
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
        root.addView(name);
        root.addView(date);
        root.addView(location);
        btn("Создать", v -> {
            try {
                JSONObject data = new JSONObject();
                data.put("event_name", name.getText().toString().trim());
                data.put("start_date", date.getText().toString().trim());
                data.put("location", location.getText().toString().trim());
                data.put("start_mode", "SELF_START");
                data.put("finish_cp_id", "FINISH");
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
        btn("Начать постановку КП", v -> showPlacementPage());
        secondaryBtn("GPS / live / веб-панель", v -> showSettingsPage());

        LinearLayout note = card();
        note.addView(text("Участники и стартовый протокол", 17, true));
        note.addView(muted("В приложении организатора не редактируем участников. Регистрация может идти самостоятельно, а правки стартового протокола лучше делать в веб-панели с ноутбука."));
        bottomMenu();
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
        EditText server = input("http://192.168.0.10:8080");
        server.setText(prefs.getString("server_url", "http://127.0.0.1:8080"));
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

    private void fetchEventBundle() {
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
                prefs.edit()
                        .putString("event_name", event.optString("event_name", prefs.getString("event_name", "")))
                        .putString("finish_cp_id", event.optString("finish_cp_id", prefs.getString("finish_cp_id", "FINISH")))
                        .putString("control_points_json", cps == null ? "[]" : cps.toString())
                        .putString("last_bundle_sync", isoNow())
                        .apply();
                toast("Список КП загружен: " + (cps == null ? 0 : cps.length()));
                showCpChecklist();
            } catch (Exception e) {
                toast(e.getMessage());
            }
        }));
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
        String url = prefs.getString("server_url", "http://127.0.0.1:8080") + "/admin";
        root.addView(text(url, 18, true));
        root.addView(text("Этот адрес открывается в браузере. Постановщик может работать офлайн, а после связи выгрузить координаты через кнопку синхронизации.", 16, false));
        btn("Назад", v -> showHome());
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
