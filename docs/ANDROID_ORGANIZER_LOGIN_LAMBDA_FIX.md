# Fix сборки Android-приложения организатора

## Ошибка

Gradle падал на компиляции:

```text
local variables referenced from a lambda expression must be final or effectively final
.putString("server_url", base)
```

## Причина

Переменная `base` сначала создавалась, затем изменялась:

```java
String base = ...
if (base.isEmpty()) base = ...
```

После этого Java не разрешала использовать её внутри lambda.

## Исправление

Добавлена final-переменная:

```java
String baseInput = cleanUrl(server.getText().toString().trim());
final String baseUrl = baseInput.isEmpty() ? "https://marks.24virtual-tour.ru" : baseInput;
```

И дальше в lambda используется `baseUrl`.
