# Linux System Suite

Программа для ухода за системой Linux (GTK4 / libadwaita): анализ места, очистка, резервные копии с версиями,
менеджер дисков и разделов (в том числе флешек), восстановление файлов и разделов, образы дисков, проверка поверхности,
автозапуск и встроенная справка на 10 языках. Опасные действия всегда спрашивают подтверждение.

A system care suite for Linux (GTK4 / libadwaita): disk space analyzer, cleaner, versioned backups, disk and partition
manager (USB flash drives too), file and partition recovery, disk images, surface check, startup apps and built-in help
in 10 languages. Dangerous actions always ask for confirmation.

## Установка / Install

Скачайте `.deb` со страницы [Releases](../../releases) и выполните (Ubuntu, Linux Mint, Debian):

```
sudo apt install ./linux-system-suite_<версия>_all.deb
```

## Приватность / Privacy

Программа ничего не отправляет сама: нет телеметрии. Обновления проверяются только по кнопке.
Отчёт об ошибке не содержит личных данных и отправляется только вручную.

## Для разработчиков / Development

```
python3 -m pytest -q app core/tests      # тесты (интерфейс GTK в них не нужен)
tools/build_deb.sh                       # сборка пакета .deb
```

Каждое изменение на GitHub проверяется автоматически (вкладка Actions): тесты на Ubuntu 24.04 / 26.04 и Linux Mint 22,
сборка и установка пакета, снимки окон программы. Выпуск создаётся при публикации тега: `git tag v1.31 && git push origin v1.31`.

## Лицензия / License

GPL-3.0-only плюс дополнительные условия: [LICENSE](LICENSE), [ADDITIONAL-TERMS.txt](ADDITIONAL-TERMS.txt).
Автор: [VanSerhii](https://github.com/VanSerhii).
