# Linux System Suite

Программа для обслуживания компьютера с Linux: показывает состояние системы и дисков, освобождает место,
делает резервные копии, работает с разделами и помогает вернуть удалённые файлы. Интерфейс на GTK 4 / libadwaita,
10 языков интерфейса и встроенная справка.

[Скачать](../../releases/latest) · [English](#english)

![Здоровье системы](docs/screenshots/health.png)

## Что умеет

**Обзор**
- **Здоровье системы** — быстрая проверка без пароля администратора: свободное место, память, мусор, старые ядра,
  автозагрузка. Графики процессора и памяти, температура, состояние дисков (SMART, наработка). Кнопка «Исправить всё»
  предлагает безопасно очистить мусор: показывает, что и сколько будет удалено, и ждёт подтверждения.
- **Что случилось?** — помощник для частых ситуаций («не хватает места», «удалил файлы», «диск шумит»):
  подсказывает, что делать и в каком порядке.

**Диски и данные**
- **Место на диске** — какие папки занимают больше всего, большие файлы и дубликаты.
- **Диск Менеджер** — карта дисков и разделов: создание, изменение размера, перемещение, объединение и разделение,
  форматирование, метки, проверка ошибок, TRIM, GPT ↔ MBR. Изменения сначала встают в очередь и применяются по кнопке;
  таблицу разделов можно откатить.
- **Резервные копии** — копии папок на другой диск или в облако с историей версий, расписанием, сжатием и паролем.
  Образы дисков: создать, восстановить, клонировать диск на диск, открыть образ как обычный диск.
- **Восстановление** — Корзина, удалённые файлы, пропавшие разделы, починка таблицы разделов и файловых систем,
  копия сбойного диска, проверка поверхности.

**Система**
- **Очистка** — ненужные пакеты, скачанные установщики, кэш миниатюр, Корзина, старые версии Snap, журналы.
  Перед очисткой видно, что и сколько будет удалено.
- **Деинсталлятор** — программы из APT, Flatpak и Snap с размером, удаление нескольких сразу; ядра и источники пакетов.
- **Автозагрузка**, **ОЗУ и процессы**, **Журнал действий**, **О системе**.
- Виджет для верхней панели GNOME: диски, нагрузка и ход операций без открытия программы.

## Снимки экрана

| | |
|---|---|
| ![Диск Менеджер](docs/screenshots/disk-manager.png) | ![Резервные копии и образы дисков](docs/screenshots/backup.png) |
| Диск Менеджер | Резервные копии и образы дисков |
| ![Очистка системы](docs/screenshots/cleanup.png) | ![Деинсталлятор](docs/screenshots/uninstaller.png) |
| Очистка системы | Деинсталлятор |
| ![Что случилось?](docs/screenshots/what-happened.png) | |
| Помощник «Что случилось?» | |

Снимки сделаны автоматически в GitHub Actions: диск-менеджер показан на тестовом образе диска.

## Установка

Ubuntu 24.04 и новее, Linux Mint 22 и новее, Debian 13. Скачайте `linux-system-suite_<версия>_all.deb`
со страницы [Releases](../../releases/latest) и установите:

```
sudo apt install ./linux-system-suite_<версия>_all.deb
```

Программа появится в меню приложений. Обновление — так же, новым пакетом. Удаление: `sudo apt remove linux-system-suite`
(резервные копии, журналы и настройки остаются).

Недостающие утилиты для отдельных функций (smartmontools, testdisk, ddrescue и другие) программа показывает сама
и предлагает поставить.

## Безопасность и приватность

- Всё, что меняет диски или удаляет данные, выполняется только после подтверждения. Для форматирования, удаления
  и стирания раздела нужно набрать его имя. Системный диск защищён от операций.
- Перед починкой служебные данные диска сохраняются, таблицу разделов можно откатить.
- Программа ничего не отправляет сама: телеметрии нет, обновления проверяются только по кнопке. Отчёт об ошибке
  не содержит личных данных и отправляется только вручную.

## Ответственность

Программа старается защитить от ошибок: спрашивает подтверждение, показывает, что именно будет изменено, сохраняет
служебные данные дисков. Но работа с дисками, разделами и файлами всегда связана с риском, и решения принимаете вы.
Прежде чем менять разделы, форматировать или восстанавливать данные, сделайте копию важного и внимательно прочитайте,
что программа собирается сделать. Она распространяется «как есть», без гарантий (подробнее в [лицензии](LICENSE)).

## Для разработчиков

```
python3 run.py                           # запуск из исходников
python3 -m pytest -q app core/tests      # тесты (интерфейс GTK для них не нужен)
tools/build_deb.sh                       # сборка пакета .deb
```

Каждое изменение проверяется в GitHub Actions: тесты на Ubuntu 24.04 / 26.04 и Linux Mint 22, сборка и установка пакета,
снимки окон. Выпуск создаётся при публикации тега: `git tag v1.32 && git push origin v1.32`.

## Лицензия

GPL-3.0-only с дополнительными условиями: [LICENSE](LICENSE), [ADDITIONAL-TERMS.txt](ADDITIONAL-TERMS.txt).
Автор — [VanSerhii](https://github.com/VanSerhii).

---

## English

A maintenance tool for Linux computers: shows the state of the system and disks, frees up space, makes backups,
works with partitions and helps recover deleted files. GTK 4 / libadwaita interface in 10 languages, with built-in help.

**Features**
- **System health** — a quick check without an administrator password: free space, memory, junk, old kernels,
  startup apps; CPU and memory charts, temperature, disk health (SMART). The "Fix everything" button offers to safely
  clean up junk, listing what will be deleted first.
- **What happened?** — a guide for common situations (no free space, deleted files, a noisy disk).
- **Disk space** — largest folders, large files and duplicates.
- **Disk Manager** — disk and partition map: create, resize, move, merge, split, format, label, check, TRIM, GPT ↔ MBR.
  Changes are queued and applied on request; the partition table can be rolled back.
- **Backups** — versioned folder backups to another disk or the cloud, with schedule, compression and a password.
  Disk images: create, restore, clone disk to disk, open an image as a regular disk.
- **Recovery** — Trash, deleted files, lost partitions, partition table and file system repair, rescue copy
  of a failing disk, surface check.
- **Cleanup**, **Uninstaller** (APT, Flatpak, Snap), **Startup apps**, **RAM and processes**, **Activity log**,
  **About system**, and a GNOME top bar widget.

**Install** (Ubuntu 24.04+, Linux Mint 22+, Debian 13): download `linux-system-suite_<version>_all.deb`
from [Releases](../../releases/latest) and run `sudo apt install ./linux-system-suite_<version>_all.deb`.

**Safety and privacy:** anything that changes disks or deletes data asks for confirmation first; formatting, deleting
or wiping a partition requires typing its name; the system disk is protected. No telemetry; updates are checked only
when you ask; bug reports contain no personal data and are sent only manually.

**Responsibility:** the program tries to protect you from mistakes (confirmations, a preview of every change, saved disk
metadata), but working with disks, partitions and files always carries risk, and the decisions are yours. Before changing
partitions, formatting or recovering data, back up what matters and read what the program is about to do. It is provided
"as is", without warranty (see the [license](LICENSE)).

**License:** GPL-3.0-only with additional terms ([LICENSE](LICENSE), [ADDITIONAL-TERMS.txt](ADDITIONAL-TERMS.txt)).
Author: [VanSerhii](https://github.com/VanSerhii).
