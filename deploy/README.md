# Руководство по развёртыванию «Мобильная отметка» на сервере

Серверная часть **sportorg-mobile-marking** представляет собой высокопроизводительный асинхронный многопоточный Python-сервис со встроенной базой SQLite в режиме WAL (Write-Ahead Logging). Она не требует установки внешних тяжелых СУБД (PostgreSQL, MySQL) или брокеров очередей (Redis), поэтому крайне надежна и нетребовательна к ресурсам (достаточно 1 vCPU и 512 МБ – 1 ГБ RAM).

---

## 🚀 Способы развёртывания

Выберите наиболее удобный сценарий:

| Сценарий | Для кого | Преимущества |
|---|---|---|
| **[Вариант 1: Docker Compose](#вариант-1-развёртывание-через-docker-compose-рекомендуется)** | Любой Linux-сервер (VPS, дедик, облако) | Изолированное окружение, автоперезапуск, защита томов данных, обновление одной командой |
| **[Вариант 2: Нативный Ubuntu VPS](#вариант-2-автоматическая-установка-на-ubuntu-vps-systemd--nginx--lets-encrypt)** | Чистый сервер Ubuntu 22.04 / 24.04 | Скрипт «под ключ» с Nginx, автоматическим бесплатным SSL (Certbot) и системным watchdog |
| **[Вариант 3: Полевой LAN-сервер](#вариант-3-автономный-сервер-в-лесу-локальная-сеть-lan)** | Ноутбук / Raspberry Pi в шатре на поляне | Работает полностью офлайн без доступа к интернету через Wi-Fi роутер |

---

## Вариант 1: Развёртывание через Docker Compose (Рекомендуется)

Самый быстрый и изолированный способ для любого сервера с установленным Docker.

### 1. Подготовка
Убедитесь, что на сервере установлены `docker` и `docker compose`:
```bash
docker --version
docker compose version
```

### 2. Клонирование и настройка
```bash
git clone https://github.com/KOKOC-git/sportorg-mobile-marking.git
cd sportorg-mobile-marking

# Создайте файл переменных окружения из шаблона
cp .env.example .env
```

Отредактируйте `.env`:
```ini
# Порт на сервере (обычно 8080 или 80)
PORT=8080

# Публичный адрес вашего сервера (для правильных QR-кодов участников)
MOBILE_MARKING_PUBLIC_BASE_URL=https://marks.myclub.ru

# Логин и пароль администратора для входа в /admin
MOBILE_MARKING_ADMIN_EMAIL=admin@myclub.ru
MOBILE_MARKING_ADMIN_PASSWORD=ОченьНадежныйПароль123

# Секретный токен репликации между судейскими телефонами и сервером
MOBILE_MARKING_REPLICATION_TOKEN=секретный-ключ-для-синхронизации
```

### 3. Запуск
```bash
docker compose up -d --build
```

### 4. Проверка и управление
- **Статус контейнера и healthcheck**:
  ```bash
  docker compose ps
  ```
  *(Статус должен быть `Up (healthy)`)*

- **Просмотр логов в реальном времени**:
  ```bash
  docker compose logs -f
  ```

- **Перезапуск**:
  ```bash
  docker compose restart
  ```

- **Где хранятся данные**:
  База данных сохраняется в папке `./data/mobile_marking.db` на хосте. При любых перезапусках, пересборках или обновлениях образов данные не теряются.

---

## Вариант 2: Автоматическая установка на Ubuntu VPS (systemd + Nginx + Let's Encrypt)

Для развертывания на «чистом» сервере Ubuntu 22.04 / 24.04 с публичным доменом и бесплатным сертификатом SSL.

### 1. Настройка DNS
Создайте в DNS вашего домена `A-запись`:
```
marks.myclub.ru  ->  IP_АДРЕС_ВАШЕГО_VPS
```

### 2. Запуск автоустановщика
Подключитесь к VPS по SSH и выполните:
```bash
git clone https://github.com/KOKOC-git/sportorg-mobile-marking.git /tmp/marking-src
cd /tmp/marking-src

# Запустите установку под root (укажите ваш домен и email для SSL)
sudo DOMAIN=marks.myclub.ru EMAIL=admin@myclub.ru bash deploy/install_vps_ubuntu.sh
```

### 3. Что делает скрипт:
- Создает рабочую директорию `/opt/mobile-marking/` и пользователя `www-data`.
- Разворачивает виртуальное окружение `venv` и ставит зависимости.
- Генерирует надёжные пароли и файл `.env`.
- Настраивает системный сервис `systemd` (`mobile-marking.service`) с автоперезапуском при сбоях.
- Конфигурирует Nginx в качестве reverse-proxy.
- Запрашивает и настраивает SSL-сертификат Let's Encrypt.
- Активирует таймер-сторож (`mobile-marking-health.timer`), который проверяет `/api/health` и перезапускает зависший сервис при необходимости.
- Выводит реквизиты доступа на экран и сохраняет их в `/opt/mobile-marking/SHOW_ACCESS_INFO.txt`.

### 4. Управление службой на VPS:
- Статус службы: `sudo systemctl status mobile-marking`
- Логи сервиса: `sudo journalctl -u mobile-marking -f`
- Перезапуск: `sudo systemctl restart mobile-marking`
- Проверка watchdog: `sudo systemctl status mobile-marking-health.timer`

---

## Вариант 3: Автономный сервер в лесу (Локальная сеть LAN)

Если соревнования проходят в местности без интернета и мобильной связи:

1. Подключите ноутбук секретариата к обычному Wi-Fi роутеру (через кабель Ethernet или Wi-Fi).
2. Запустите сервис:
   ```bash
   python3 backend/server.py --host 0.0.0.0 --port 8080
   ```
   *Или через `docker compose up -d`.*

3. В терминале отобразится локальный адрес:
   ```
   Мобильная отметка server
   Local: http://127.0.0.1:8080/admin
   LAN:   http://192.168.1.100:8080/admin
   ```
4. Участники и судьи подключаются к Wi-Fi роутеру и сканируют QR-код подключения с экрана компьютера секретаря или распечатанных бланков. Все отметки и live-протоколы работают внутри локальной сети мгновенно.

---

## 💾 Резервное копирование базы данных SQLite

SQLite в режиме WAL позволяет делать **горячие резервные копии без остановки сервера**.

### Горячий бэкап одной командой:
```bash
python3 -c "import sqlite3; src=sqlite3.connect('data/mobile_marking.db'); dst=sqlite3.connect('backups/marking_$(date +%Y%m%d_%H%M%S).db'); src.backup(dst); dst.close(); src.close()"
```

### Настройка бэкапа по расписанию (crontab):
Откройте планировщик:
```bash
crontab -e
```
Добавьте строку для создания резервной копии каждый час:
```cron
0 * * * * cd /opt/mobile-marking && python3 -c "import sqlite3; src=sqlite3.connect('data/mobile_marking.db'); dst=sqlite3.connect('backups/marking_$(date +\%Y\%m\%d_\%H\%M\%S).db'); src.backup(dst); dst.close(); src.close()"
```

---

## 🔄 Обновление до новой версии

### Для Docker Compose:
```bash
cd sportorg-mobile-marking
git pull
docker compose up -d --build
```
*(База данных в `./data/` остаётся нетронутой).*

### Для нативного VPS:
```bash
sudo bash deploy/update_vps_ubuntu.sh
```
*(Скрипт автоматически снимет свежий бэкап базы перед применением обновления).*
