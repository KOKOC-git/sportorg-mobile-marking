# Автоматический запуск на Ubuntu VPS

## 1. DNS

Создай A-запись:

```text
marks.24virtual-tour.ru -> IP VPS
```

## 2. Загрузка архива

Загрузи архив на VPS, например в `/home/ubuntu/`.

## 3. Распаковка

```bash
cd /home/ubuntu
unzip mobile-marking-vps-auto-install.zip
cd mobile-marking
```

## 4. Один запуск установки

```bash
sudo bash deploy/install_vps_ubuntu.sh marks.24virtual-tour.ru your@email.ru
```

Если домен ещё не направлен на VPS и HTTPS пока не нужен:

```bash
sudo SKIP_SSL=1 bash deploy/install_vps_ubuntu.sh marks.24virtual-tour.ru
```

После настройки DNS можно выпустить сертификат:

```bash
sudo certbot --nginx -d marks.24virtual-tour.ru
```

## 5. Адреса

```text
https://marks.24virtual-tour.ru/admin
https://marks.24virtual-tour.ru/participant
https://marks.24virtual-tour.ru/api/health
```

## 6. Проверка

```bash
sudo bash deploy/check_vps_status.sh
```

## 7. Обновление проекта

Распакуй новый архив, зайди в папку и запусти:

```bash
sudo bash deploy/update_vps_ubuntu.sh
```

Скрипт перед обновлением сделает резервную копию SQLite-базы в `/opt/mobile-marking/backups`.

## 8. Логи

```bash
sudo journalctl -u mobile-marking -f
```
