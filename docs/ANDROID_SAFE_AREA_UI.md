# Android Safe Area UI Fix

Обновлены Android-приложения участника и постановщика.

Что исправлено:

- основные экраны теперь учитывают высоту системного статус-бара;
- нижний отступ учитывает системную навигационную панель;
- QR-сканер также получает safe-area отступы сверху и снизу;
- верхние поля и заголовки не должны залезать под фронтальную камеру, вырез экрана, статус-бар и системные панели;
- добавлен светлый status bar/navigation bar для лучшей читаемости.

Затронутые файлы:

- `participant-app/app/src/main/java/ru/mobilemarking/mobilemarking/participant/MainActivity.java`
- `participant-app/app/src/main/java/ru/mobilemarking/mobilemarking/participant/QrScanActivity.java`
- `judge-app/app/src/main/java/ru/mobilemarking/mobilemarking/judge/MainActivity.java`
- `judge-app/app/src/main/java/ru/mobilemarking/mobilemarking/judge/QrScanActivity.java`

После обновления нужно пересобрать оба приложения в Android Studio.
