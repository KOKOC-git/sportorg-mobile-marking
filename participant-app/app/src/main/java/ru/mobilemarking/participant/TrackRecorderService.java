package ru.mobilemarking.participant;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;

public class TrackRecorderService extends Service implements LocationListener {
    public static final String ACTION_START = "ru.mobilemarking.participant.TRACK_START";
    public static final String ACTION_STOP = "ru.mobilemarking.participant.TRACK_STOP";

    private static final String CHANNEL_ID = "track_recording";
    private static final int NOTIFICATION_ID = 2401;
    private static final long TRACK_MIN_INTERVAL_MS = 3000L;
    private static final long SYNC_MIN_INTERVAL_MS = 30000L;
    private static final int SYNC_BATCH_SIZE = 100;
    private static final String STATUS_ON_COURSE = "ON_COURSE";
    private static final String STATUS_TIME_EXCEEDED = "TIME_EXCEEDED";

    private SharedPreferences prefs;
    private TrackDb db;
    private LocationManager locationManager;
    private PowerManager.WakeLock wakeLock;
    private long lastTrackSavedElapsedMs = 0L;
    private long lastSyncElapsedMs = 0L;
    private final AtomicBoolean syncInProgress = new AtomicBoolean(false);

    @Override public void onCreate() {
        super.onCreate();
        prefs = getSharedPreferences("participant_state", MODE_PRIVATE);
        db = new TrackDb(this);
        locationManager = (LocationManager) getSystemService(LOCATION_SERVICE);
        createNotificationChannel();
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : ACTION_START;
        if (ACTION_STOP.equals(action)) {
            stopTracking();
            stopSelf();
            return START_NOT_STICKY;
        }
        startForeground(NOTIFICATION_ID, buildNotification());
        acquireWakeLock();
        startLocationUpdates();
        return START_STICKY;
    }

    @Override public void onDestroy() {
        stopTracking();
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) {
        return null;
    }

    private boolean shouldRecord() {
        String status = prefs.getString("status", "");
        return STATUS_ON_COURSE.equals(status) || STATUS_TIME_EXCEEDED.equals(status);
    }

    private void stopTracking() {
        try {
            if (locationManager != null) locationManager.removeUpdates(this);
        } catch (Exception ignored) {}
        try {
            if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        } catch (Exception ignored) {}
    }

    private void acquireWakeLock() {
        try {
            if (wakeLock == null) {
                PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "MobileMarking:TrackRecorder");
                wakeLock.setReferenceCounted(false);
            }
            if (!wakeLock.isHeld()) wakeLock.acquire();
        } catch (Exception ignored) {}
    }

    private void startLocationUpdates() {
        try {
            if (locationManager == null) return;
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
                locationManager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000, 1, this);
            }
            if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
                locationManager.requestLocationUpdates(LocationManager.NETWORK_PROVIDER, 5000, 5, this);
            }
            try {
                locationManager.requestLocationUpdates(LocationManager.PASSIVE_PROVIDER, 3000, 1, this);
            } catch (Exception ignored) {}
        } catch (Exception ignored) {}
    }

    @Override public void onLocationChanged(Location location) {
        if (!shouldRecord() || location == null) {
            return;
        }
        long now = SystemClock.elapsedRealtime();
        if (now - lastTrackSavedElapsedMs >= TRACK_MIN_INTERVAL_MS) {
            lastTrackSavedElapsedMs = now;
            saveTrackPoint(location);
        }
        if (now - lastSyncElapsedMs >= SYNC_MIN_INTERVAL_MS) {
            lastSyncElapsedMs = now;
            syncTracksAsync();
        }
    }

    @Override public void onProviderEnabled(String provider) {}
    @Override public void onProviderDisabled(String provider) {}
    @Override public void onStatusChanged(String provider, int status, Bundle extras) {}

    private void saveTrackPoint(Location loc) {
        try {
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

    private void syncTracksAsync() {
        if (!syncInProgress.compareAndSet(false, true)) return;
        new Thread(() -> {
            try {
                JSONArray arr = db.unsyncedTracks(SYNC_BATCH_SIZE);
                if (arr.length() == 0) return;
                String token = prefs.getString("event_token", "");
                String base = apiBase();
                if (token.isEmpty() || base.isEmpty()) return;
                JSONObject data = new JSONObject();
                data.put("event_token", token);
                data.put("track_points", arr);
                JSONObject response = new JSONObject(http("POST", base + "/tracks/bulk", data.toString()));
                if (response.optBoolean("ok")) {
                    applyServerTimeFromResponse(response);
                    db.markTracksSynced(arr);
                }
            } catch (Exception ignored) {
            } finally {
                syncInProgress.set(false);
            }
        }).start();
    }

    private String http(String method, String urlStr, String body) throws Exception {
        URL url = new URL(urlStr);
        HttpURLConnection c = (HttpURLConnection) url.openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(7000);
        c.setReadTimeout(12000);
        c.setRequestProperty("Accept", "application/json");
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            try (OutputStream os = c.getOutputStream()) {
                os.write(body.getBytes(StandardCharsets.UTF_8));
            }
        }
        try {
            InputStream is = c.getResponseCode() >= 400 ? c.getErrorStream() : c.getInputStream();
            if (is == null) return "{}";
            try (InputStream responseStream = is) {
                byte[] bytes = responseStream.readAllBytes();
                return new String(bytes, StandardCharsets.UTF_8);
            }
        } finally {
            c.disconnect();
        }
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

    private String deviceId() {
        String id = prefs.getString("device_id", "");
        if (id.isEmpty()) {
            id = UUID.randomUUID().toString();
            prefs.edit().putString("device_id", id).apply();
        }
        return id;
    }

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

    private String isoNow() {
        SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSXXX", Locale.US);
        return sdf.format(new Date());
    }

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationChannel ch = new NotificationChannel(
                CHANNEL_ID,
                "Запись GPS-трека",
                NotificationManager.IMPORTANCE_LOW
        );
        ch.setDescription("Фоновая запись трека участника на дистанции");
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm != null) nm.createNotificationChannel(ch);
    }

    private Notification buildNotification() {
        Intent openIntent = new Intent(this, MainActivity.class);
        PendingIntent pi = PendingIntent.getActivity(
                this,
                0,
                openIntent,
                Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE : 0
        );

        Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);

        b.setContentTitle("Мобильная отметка")
                .setContentText("Запись GPS-трека активна")
                .setSmallIcon(android.R.drawable.ic_menu_mylocation)
                .setContentIntent(pi)
                .setOngoing(true)
                .setShowWhen(false);

        if (Build.VERSION.SDK_INT >= 31) {
            b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        }
        return b.build();
    }

    static class TrackDb extends SQLiteOpenHelper {
        TrackDb(Context c) {
            super(c, "participant_marks.db", null, 2);
        }

        public void onCreate(SQLiteDatabase db) {
            db.execSQL("CREATE TABLE IF NOT EXISTS marks(mark_id TEXT PRIMARY KEY, cp_id TEXT, timestamp_device TEXT, mark_type TEXT, raw_json TEXT, sync_status TEXT)");
            db.execSQL("CREATE TABLE IF NOT EXISTS track_points(track_point_id TEXT PRIMARY KEY, timestamp_device TEXT, raw_json TEXT, sync_status TEXT)");
        }

        public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
            onCreate(db);
        }

        void insertTrackPoint(JSONObject point) throws Exception {
            SQLiteDatabase d = getWritableDatabase();
            ContentValues v = new ContentValues();
            v.put("track_point_id", point.getString("track_point_id"));
            v.put("timestamp_device", point.getString("timestamp_device"));
            v.put("raw_json", point.toString());
            v.put("sync_status", "PENDING");
            d.insertWithOnConflict("track_points", null, v, SQLiteDatabase.CONFLICT_IGNORE);
        }

        JSONArray unsyncedTracks(int limit) {
            JSONArray arr = new JSONArray();
            Cursor c = getReadableDatabase().rawQuery(
                    "SELECT raw_json FROM track_points WHERE sync_status!='SYNCED' ORDER BY timestamp_device LIMIT ?",
                    new String[]{String.valueOf(limit)}
            );
            try {
                while (c.moveToNext()) arr.put(new JSONObject(c.getString(0)));
            } catch (Exception ignored) {
            } finally {
                c.close();
            }
            return arr;
        }

        void markTracksSynced(JSONArray arr) {
            SQLiteDatabase d = getWritableDatabase();
            try {
                for (int i = 0; i < arr.length(); i++) {
                    d.execSQL("UPDATE track_points SET sync_status='SYNCED' WHERE track_point_id=?", new Object[]{arr.getJSONObject(i).getString("track_point_id")});
                }
            } catch (Exception ignored) {}
        }
    }
}
