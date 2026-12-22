#!/bin/bash
# Одна команда: пересоздать тестовый диск, запустить программу, после закрытия проверить данные.
#   ./tools/test_ui.sh ext4      или      ./tools/test_ui.sh ntfs
cd "$(dirname "$0")/.." || exit 1
FS="${1:-ext4}"
sudo ./tools/make_test_loop.sh destroy >/dev/null 2>&1
sudo ./tools/make_test_loop.sh create "$FS" || { echo "Не удалось создать тестовый диск"; exit 1; }
echo "Открываю программу. Вкладка «Диск Менеджер», галка «loop»."
SUITE_SHOW_LOOP=1 PYTHONDONTWRITEBYTECODE=1 python3 run.py
echo; echo "Программа закрыта. Проверяю данные:"
sudo ./tools/make_test_loop.sh verify
echo "Чтобы удалить тестовый диск: sudo ./tools/make_test_loop.sh destroy"
