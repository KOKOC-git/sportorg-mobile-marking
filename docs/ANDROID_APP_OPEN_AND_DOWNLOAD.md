# Android: открыть приложение и скачать APK с сайта

Добавлено:

- `/android` — страница скачивания Android APK;
- `/download/android/participant.apk` — скачивание APK;
- `/android/open/{event_id}` — страница, которая пытается открыть Android-приложение и даёт fallback на PWA/APK.

## Как загрузить APK на VPS

Соберите APK участника в Android Studio. Затем загрузите файл на VPS:

```bash
scp app-debug.apk root@SERVER_IP:/opt/mobile-marking/backend/downloads/participant-android.apk
```

Или через WinSCP положите файл сюда:

```text
/opt/mobile-marking/backend/downloads/participant-android.apk
```

## Deep link

Android-приложение участника теперь поддерживает ссылку:

```text
mobilemarking://event?server_url=...&event_id=...&event_token=...
```

Сайт использует Android intent-link, чтобы открыть приложение из Chrome/Android-браузера.
