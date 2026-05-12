# Исправление обновления брендинга на существующем VPS

Если после обновления бренд на сайте остался прежним, значит файлы могли обновиться в другом каталоге,
а запущенная systemd-служба продолжает работать из старого каталога:

- `/opt/sportorg-mobile-marking`
- `sportorg-mobile-marking.service`

В этом архиве `deploy/update_vps_ubuntu.sh` специально настроен на текущий рабочий путь и службу,
чтобы обновить именно тот сервер, который сейчас обслуживает сайт.

После обновления проверьте:

```bash
grep -R "SportOrg" /opt/sportorg-mobile-marking/backend/server.py /opt/sportorg-mobile-marking/backend/web-participant || true
systemctl status sportorg-mobile-marking --no-pager
```
