# Полноценное native iOS-приложение участника

Открывать в Xcode:

```text
participant-ios-native/MobileMarkingParticipantNative.xcodeproj
```

Что добавлено:
- подключение к событию по QR;
- поиск участника по номеру;
- саморегистрация;
- старт/финиш;
- запись GPS через CoreLocation;
- Background Modes → Location updates;
- локальное хранение GPS-точек в UserDefaults;
- отправка трека на `/tracks/bulk`.

Для работы в фоне в Xcode проверьте:

```text
Signing & Capabilities → Background Modes → Location updates
```

На iPhone нужно разрешить геолокацию «Всегда».

NFC для iOS пока не включён в этот проект, потому что CoreNFC требует отдельной capability/entitlement и проверки на реальном устройстве.


## Исправление подписи для Personal Team

В этой версии убрана зависимость от NFC Tag Reading capability и установлен Bundle Identifier:

```text
ru.izyryanov.mobilemarking.participant
```

Если Xcode снова пишет, что Personal Team не поддерживает NFC Tag Reading:

1. Откройте Target `MobileMarkingParticipantNative`.
2. Перейдите в `Signing & Capabilities`.
3. Удалите capability `NFC Tag Reading`, если она там есть.
4. Оставьте `Background Modes` → `Location updates`.
5. Проверьте Bundle Identifier. Для личной команды он должен быть уникальным, например:

```text
ru.izyryanov.mobilemarking.participant
```

Для NFC на iOS нужен платный Apple Developer Program, на Personal Team эта capability недоступна.
