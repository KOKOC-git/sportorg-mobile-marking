# Установка Python для запуска серверной части на Windows

Если при запуске `run_server_windows.bat` появляется сообщение:

```text
Python was not found; run without arguments to install from the Microsoft Store...
```

значит Windows не видит установленный Python или вместо него запускает ярлык Microsoft Store.

## Вариант 1 — установить Python

1. Скачайте Python 3.11 или новее с официального сайта python.org.
2. Запустите установщик.
3. На первом экране обязательно поставьте галочку:

```text
Add python.exe to PATH
```

4. Нажмите `Install Now`.
5. После установки закройте старое окно командной строки и снова запустите:

```text
backend/run_server_windows.bat
```

## Вариант 2 — отключить ярлык Microsoft Store

Если Python уже установлен, но Windows всё равно пишет `Python was not found`:

1. Откройте `Параметры Windows`.
2. Перейдите в `Приложения`.
3. Откройте `Дополнительные параметры приложений`.
4. Откройте `Псевдонимы выполнения приложений`.
5. Отключите:

```text
python.exe
python3.exe
```

для Microsoft Store.

После этого снова запустите `run_server_windows.bat`.

## Проверка

В командной строке должно работать одно из трёх:

```bat
py -3 --version
python --version
python3 --version
```

Если хотя бы одна команда показывает версию Python, сервер должен запуститься.
