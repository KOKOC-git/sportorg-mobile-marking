# VPS → домашний сервер: резервная репликация

Рекомендуемая схема:

```text
участники / PWA / Android
        ↓
VPS по домену
        ↓
VPS сохраняет данные в свою SQLite-базу
        ↓
домашний ПК периодически забирает копию данных с VPS
```

Домашнему ПК не нужен белый IP: он сам делает исходящее HTTPS-соединение к VPS.

## 1. На VPS

В `.env` или в systemd-service задайте токен:

```env
MOBILE_MARKING_REPLICATION_TOKEN=сложный_секретный_токен
```

Перезапустите backend.

Проверка:

```text
https://marks.24virtual-tour.ru/api/replication/status?token=сложный_секретный_токен
```

Экспорт всех данных:

```text
https://marks.24virtual-tour.ru/api/replication/export?token=сложный_секретный_токен
```

Экспорт одного соревнования:

```text
https://marks.24virtual-tour.ru/api/replication/export?token=сложный_секретный_токен&event_id=event_xxx
```

## 2. На домашнем ПК

Откройте файл:

```text
replication/pull_from_vps_windows.bat
```

Укажите:

```bat
set MOBILE_MARKING_VPS_URL=https://marks.24virtual-tour.ru
set MOBILE_MARKING_REPLICATION_TOKEN=тот_же_токен_что_на_VPS
set MOBILE_MARKING_MOBILE_DB=..\backend\mobile_marking.db
```

Запустите:

```text
replication/pull_from_vps_windows.bat
```

После этого домашняя SQLite-база получит копию данных с VPS.

## 3. Автосинхронизация на Windows

Можно добавить запуск `pull_from_vps_windows.bat` в Планировщик заданий Windows, например каждые 5–10 минут.

## 4. Что синхронизируется

- events;
- participants;
- control_points;
- courses;
- course_controls;
- marks;
- track_points;
- app_events.

## 5. Важное ограничение

Это резервная репликация VPS → дом. Если вы меняете данные на домашнем сервере, они автоматически не отправляются обратно на VPS. Рабочим источником данных считается VPS.
