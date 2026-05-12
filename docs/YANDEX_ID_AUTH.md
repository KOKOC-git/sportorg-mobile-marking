# Авторизация через Яндекс ID

Добавлена авторизация через Яндекс ID для двух ролей:

- представитель команды;
- организатор.

## Представитель команды

Страница:

```text
/team/login
/team/register
```

Кнопка:

```text
Войти через Яндекс ID
```

Если пользователь входит через Яндекс ID, email считается подтверждённым автоматически.
Если представителя с таким email ещё нет, он создаётся автоматически.

## Организатор

Страница:

```text
/login
```

Кнопка:

```text
Войти через Яндекс ID
```

Для организатора вход через Яндекс ID разрешён только если email уже есть в таблице организаторов и подтверждён главным администратором.

## Настройка приложения в Яндекс OAuth

В Яндекс OAuth нужно создать приложение типа Web service.

Redirect URI:

```text
https://marks.24virtual-tour.ru/auth/yandex/callback
```

Если тестируете по HTTP:

```text
http://marks.24virtual-tour.ru/auth/yandex/callback
```

Лучше использовать HTTPS.

## Переменные .env

Добавить в файл:

```env
MOBILE_MARKING_YANDEX_CLIENT_ID=...
MOBILE_MARKING_YANDEX_CLIENT_SECRET=...
```

Можно также использовать короткие имена:

```env
YANDEX_CLIENT_ID=...
YANDEX_CLIENT_SECRET=...
```

После изменения `.env`:

```bash
sudo systemctl restart sportorg-mobile-marking
```
