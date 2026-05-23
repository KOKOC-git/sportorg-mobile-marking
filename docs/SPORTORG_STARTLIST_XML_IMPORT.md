# Импорт стартового протокола SportOrg XML

В панель организатора добавлен импорт стартового протокола из SportOrg.

## Где находится

```text
Панель организатора → Участники → Импорт стартового протокола SportOrg XML
```

## Поддерживаемый формат

IOF XML 3.0:

```xml
<StartList xmlns="http://www.orienteering.org/datastandard/3.0">
```

Экспорт из SportOrg, например:

```text
creator="SportOrg v1.8.0b1"
```

## Что импортируется

Из `ClassStart/Class`:

- `Class/Name` → группа участника;
- `Class/Id` → служебное поле `wo_aux`.

Из `PersonStart`:

- `Start/BibNumber` → стартовый номер;
- `Person/Name/Family` → фамилия;
- `Person/Name/Given` → имя и отчество;
- `Person/BirthDate` → дата рождения;
- год из `BirthDate` → год рождения;
- `Organisation/Name` → коллектив;
- `Organisation/Id` → номер коллектива;
- `Start/ControlCard` → номер чипа/SI-карты;
- `Start/StartTime` → старт по протоколу.

## Как обновляются участники

Основной ключ обновления:

```text
event_id + bib_number
```

Если участник с таким номером уже есть — он обновляется.
Если нет — создаётся новый.

## Дистанции

XML стартового протокола не содержит порядок КП. Поэтому после импорта нужно назначить:

```text
группа → дистанция
```

В этом же разделе панели организатора.
