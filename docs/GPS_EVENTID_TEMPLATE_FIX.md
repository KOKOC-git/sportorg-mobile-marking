# Исправление GPS-трансляции

Исправлена ошибка страницы:

```json
{
  "ok": false,
  "code": "SERVER_ERROR",
  "message": "name 'eventId' is not defined"
}
```

Причина: внутри Python f-string была JavaScript-строка `${eventId}`. Python пытался обработать её как свою переменную.

Исправлено: URL API GPS-трансляции теперь формируется на стороне сервера без JS template literal.
