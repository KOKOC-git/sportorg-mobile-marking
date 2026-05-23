# Приложение постановщика в панели организатора

Добавлена админская ссылка на скачивание приложения постановщика КП.

## Где находится

```text
Панель организатора → Служебное → Приложения для организаторов
```

Ссылка:

```text
/download/android/judge.apk
```

Публичная карточка события не показывает эту ссылку участникам.

## Куда загрузить APK постановщика на VPS

После сборки `judge-app` файл нужно загрузить так:

```bash
scp app-debug.apk root@213.171.4.236:/opt/sportorg-mobile-marking/backend/downloads/judge-android.apk
```

Права:

```bash
chmod 644 /opt/sportorg-mobile-marking/backend/downloads/judge-android.apk
```

## Приложение участника

Старая ссылка участника сохранена:

```text
/download/android/participant.apk
```
