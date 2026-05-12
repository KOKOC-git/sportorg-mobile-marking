# Xcode: Personal Team и NFC Tag Reading

Ошибка:

```text
Personal development teams do not support the NFC Tag Reading capability
```

Причина: бесплатная личная команда Apple ID не может выпускать provisioning profile с capability `NFC Tag Reading`.

Что сделано в этом архиве:

- для iOS-проекта участника убрана привязка к NFC capability;
- Bundle Identifier заменён на `ru.izyryanov.mobilemarking.participant`;
- Background Modes для фоновой геолокации можно оставить.

Что сделать в Xcode:

1. Открыть `participant-ios-native/MobileMarkingParticipantNative.xcodeproj`.
2. Target → `MobileMarkingParticipantNative`.
3. `Signing & Capabilities`.
4. В `Team` выбрать личный Apple ID.
5. Удалить `NFC Tag Reading`, если она появилась.
6. Оставить/добавить `Background Modes` → `Location updates`.
7. Проверить Bundle Identifier:

```text
ru.izyryanov.mobilemarking.participant
```

Если идентификатор занят, добавьте хвост, например:

```text
ru.izyryanov.mobilemarking.participant.dev1
```

NFC для iPhone добавим отдельной веткой, когда будет платный Apple Developer аккаунт и отдельная entitlement-настройка.
