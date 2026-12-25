#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
# Текст страницы выпуска на GitHub:  tools/release_notes.sh 1.32 [тег] > notes.md
# Если в CHANGELOG.md есть раздел «## 1.32», он попадает в «Что нового».
set -e
VER="$1"
TAG="${2:-v$VER}"
REPO="${GITHUB_REPOSITORY:-VanSerhii/linux-system-suite}"
cd "$(dirname "$0")/.."

NEWS=""
if [ -f CHANGELOG.md ]; then
  NEWS=$(awk -v v="## $VER" '$0 == v {on=1; next} /^## / && on {exit} on' CHANGELOG.md)
fi

cat <<NOTES
Программа для обслуживания компьютера с Linux: состояние системы и дисков, очистка, резервные копии,
работа с разделами и восстановление файлов.

![Linux System Suite](https://raw.githubusercontent.com/$REPO/$TAG/docs/screenshots/health.png)
NOTES

if [ -n "$NEWS" ]; then
  printf '\n### Что нового\n%s\n' "$NEWS"
fi

cat <<NOTES

### Какой файл скачать

| Файл | Для чего |
|---|---|
| \`linux-system-suite_${VER}_all.deb\` | Установка: Ubuntu 24.04+, Linux Mint 22+, Debian 13 |
| \`linux-system-suite-${VER}-source.tar.gz\` | Исходный код |
| \`SHA256SUMS.txt\` | Контрольные суммы файлов |

### Установка и обновление

\`\`\`
sudo apt install ./linux-system-suite_${VER}_all.deb
\`\`\`

Программа появится в меню приложений. Более старая версия заменится этой; резервные копии, журналы и настройки
сохраняются. Удаление: \`sudo apt remove linux-system-suite\`.

Проверить, что файл скачался без ошибок (в папке с файлами):

\`\`\`
sha256sum -c SHA256SUMS.txt --ignore-missing
\`\`\`

Программа ничего не отправляет сама: телеметрии нет, обновления проверяются только по кнопке.

Работа с дисками и файлами всегда связана с риском, и решения принимаете вы: перед изменением разделов, форматированием
или восстановлением сделайте копию важного. Программа распространяется «как есть», без гарантий.

---

**English.** Install on Ubuntu 24.04+, Linux Mint 22+ or Debian 13:
\`sudo apt install ./linux-system-suite_${VER}_all.deb\`. Checksums are in \`SHA256SUMS.txt\`.
No telemetry; updates are checked only when you ask.
Working with disks and files always carries risk and the decisions are yours: back up what matters before changing
partitions, formatting or recovering data. Provided "as is", without warranty.
NOTES
