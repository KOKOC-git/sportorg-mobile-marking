# Полное обновление: native iOS + цвета участников на GPS-карте

## Сайт / backend

Добавлена настройка персонального цвета участника для GPS-трансляции.

Где настраивается:

```text
/admin → Участники и группы
```

Что изменено:

- у участника появилось поле `participant_color`;
- цвет можно задать при ручном добавлении участника;
- цвет можно менять в таблице участников отдельным color picker;
- CSV-импорт поддерживает колонки `participant_color`, `color`, `цвет`;
- GPS-трансляция использует персональный цвет участника, если он задан;
- если персональный цвет не задан, используется цвет дистанции.

Миграция БД добавляет колонку автоматически:

```sql
ALTER TABLE participants ADD COLUMN participant_color TEXT DEFAULT '';
```

## iOS native

Добавлен новый проект:

```text
participant-ios-native/MobileMarkingParticipantNative.xcodeproj
```

Возможности:

- подключение к событию по QR;
- поиск участника по номеру;
- саморегистрация;
- старт и финиш;
- запись GPS через CoreLocation;
- фоновая запись через Background Modes → Location updates;
- локальное хранение GPS-точек;
- отправка GPS-точек на `/tracks/bulk`.

Ограничение:

- NFC для iOS пока не включён, потому что CoreNFC требует отдельной capability/entitlement и теста на реальном устройстве.

## Android

В комплекте остаётся актуальный participant-app с фоновой записью GPS через Foreground Service и safe-start фиксом.
