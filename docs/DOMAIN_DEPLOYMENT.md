# Запуск Мобильная отметка через домен

## Что меняется

Раньше QR соревнования содержал локальный адрес:

```text
http://192.168.0.10:8080
```

Для работы через домен QR соревнования должен содержать публичный HTTPS-адрес:

```text
https://marks.example.ru
```

Физические QR/NFC контрольных пунктов не меняются. Они по-прежнему содержат только `cp_id`.

## Вариант 1. Быстрый тест через Cloudflare Tunnel

Подходит, если сервер пока работает на вашем ноутбуке или Windows-ПК, но нужен доступ через домен.

1. Домен должен быть подключён к Cloudflare.
2. В Cloudflare Zero Trust создайте Tunnel.
3. В Public Hostname укажите:

```text
Hostname: marks.example.ru
Service:  http://localhost:8080
```

4. На компьютере с backend установите и запустите `cloudflared` по команде, которую даст Cloudflare.
5. В backend создайте файл `.env` по примеру `.env.example`:

```env
MOBILE_MARKING_PUBLIC_BASE_URL=https://marks.example.ru
```

6. Запустите backend:

```bash
python server.py --host 127.0.0.1 --port 8080
```

Панель будет доступна:

```text
https://marks.example.ru/admin
```

## Вариант 2. Нормальный запуск на VPS через Nginx + HTTPS

### 1. Скопировать проект

```bash
sudo mkdir -p /opt/mobile-marking
sudo cp -r mobile-marking/* /opt/mobile-marking/
sudo mkdir -p /opt/mobile-marking/data
sudo chown -R www-data:www-data /opt/mobile-marking
```

### 2. Настроить `.env`

```bash
cd /opt/mobile-marking/backend
sudo cp .env.example .env
sudo nano .env
```

Пример:

```env
MOBILE_MARKING_PUBLIC_BASE_URL=https://marks.example.ru
MOBILE_MARKING_MOBILE_DB=/opt/mobile-marking/data/mobile_marking.db
```

### 3. Установить зависимости

```bash
sudo apt update
sudo apt install python3 python3-pip nginx certbot python3-certbot-nginx -y
cd /opt/mobile-marking/backend
sudo -u www-data python3 -m pip install -r requirements.txt
```

### 4. Подключить systemd service

```bash
sudo cp /opt/mobile-marking/deploy/systemd/mobile-marking.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable mobile-marking
sudo systemctl start mobile-marking
sudo systemctl status mobile-marking
```

### 5. Подключить Nginx

```bash
sudo cp /opt/mobile-marking/deploy/nginx/mobile-marking.conf /etc/nginx/sites-available/mobile-marking
sudo nano /etc/nginx/sites-available/mobile-marking
```

В файле заменить `marks.example.ru` на ваш домен.

```bash
sudo ln -s /etc/nginx/sites-available/mobile-marking /etc/nginx/sites-enabled/mobile-marking
sudo nginx -t
sudo systemctl reload nginx
```

### 6. Выпустить HTTPS-сертификат

```bash
sudo certbot --nginx -d marks.example.ru
```

После этого панель должна открываться:

```text
https://marks.example.ru/admin
```

## Проверка

Откройте:

```text
https://marks.example.ru/api/health
https://marks.example.ru/api/time
https://marks.example.ru/admin
```

Создайте соревнование. В поле «Адрес сервера» должен стоять:

```text
https://marks.example.ru
```

QR соревнования будет содержать именно этот адрес. Участник сканирует QR и приложение подключается к серверу через домен.

## Важно

- Для мобильного приложения лучше использовать HTTPS, а не HTTP.
- Порт 8080 не нужно открывать наружу, если используется Nginx или Cloudflare Tunnel.
- Физические QR КП можно оставить прежними: `{"type":"cp_mark","cp_id":"31"}`.
- Меняется только QR соревнования, потому что в нём хранится адрес сервера.
