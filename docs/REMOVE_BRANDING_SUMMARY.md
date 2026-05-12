# Сводка по нейтральному брендингу

Видимые упоминания прежнего названия убраны с сайта, PWA, Android-приложений и iOS-заготовки.

Текущий временный бренд:

- «Мобильная отметка»

Технические изменения:

- Android label: «Мобильная отметка»;
- PWA name: «Мобильная отметка Web»;
- deep-link scheme: `mobilemarking://event?...`;
- Android applicationId: `ru.mobilemarking.participant` и `ru.mobilemarking.judge`;
- APK download name: `MobileMarking-Participant.apk`;
- основные переменные окружения: `MOBILE_MARKING_*`.

Перед тестом Android deep-link нужно пересобрать и переустановить APK.
