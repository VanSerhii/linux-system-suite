#!/bin/bash
# Тестовый «диск» для проверки интерфейса: файл-образ + loop-устройство.
# Трогает только свой образ ($IMG) и loop-устройство, которое сам создал.
#
#   sudo ./tools/make_test_loop.sh create [ext4|ntfs]   - создать 3 ГБ, два раздела с файлом данных
#   sudo ./tools/make_test_loop.sh verify               - проверить, что файл данных цел
#   sudo ./tools/make_test_loop.sh wipe-table           - стереть ТАБЛИЦУ разделов тестового диска (данные остаются):
#                                                         для проверки «Восстановление → Пропавший раздел»
#   sudo ./tools/make_test_loop.sh corrupt-gpt          - испортить ГЛАВНУЮ копию GPT (запасная цела): для «Починка диска»
#   sudo ./tools/make_test_loop.sh corrupt-ext4         - стереть суперблок ext4 на первом разделе (резервные целы)
#   sudo ./tools/make_test_loop.sh destroy              - отключить и удалить образ
set -u
IMG=/var/tmp/suite_ui_test.img
MNT=/var/tmp/suite_ui_test_mnt
export LC_ALL=C

need() { command -v "$1" >/dev/null || { echo "Не хватает программы: $1 (sudo apt install parted e2fsprogs ntfs-3g)"; exit 1; }; }
[ "$(id -u)" = 0 ] || { echo "Запустите через sudo"; exit 1; }

loopdev() { losetup -j "$IMG" 2>/dev/null | head -n1 | cut -d: -f1; }

case "${1:-}" in
create)
  FS="${2:-ext4}"
  case "$FS" in ext4|ntfs) ;; *) echo "Файловая система: ext4 или ntfs"; exit 1;; esac
  for t in parted losetup partprobe sha256sum mkfs.ext4; do need $t; done
  [ "$FS" = ntfs ] && need mkfs.ntfs
  [ -e "$IMG" ] && { echo "Образ уже есть ($IMG). Сначала: destroy"; exit 1; }
  truncate -s 3G "$IMG" || exit 1
  DEV=$(losetup -fP --show "$IMG") || exit 1
  parted -s "$DEV" mklabel gpt \
    mkpart p1 "$FS" 1MiB 1GiB mkpart p2 "$FS" 1GiB 2GiB || exit 1
  partprobe "$DEV"; udevadm settle; sleep 1
  for n in 1 2; do
    if [ "$FS" = ntfs ]; then mkfs.ntfs -F -Q -L "TEST$n" "${DEV}p$n" >/dev/null 2>&1
    else mkfs.ext4 -F -q -L "TEST$n" "${DEV}p$n"; fi || { echo "mkfs не удался"; exit 1; }
  done
  mkdir -p "$MNT"
  mount "${DEV}p1" "$MNT" || exit 1
  head -c 50000000 /dev/urandom > "$MNT/data.bin" && sync
  ( cd "$MNT" && sha256sum data.bin ) > /var/tmp/suite_ui_test.sha
  umount "$MNT"
  echo "Готово: $DEV ($FS). В программе отметьте галку «loop» и нажмите «Обновить»."
  echo "Разделы: ${DEV}p1 (с файлом данных) и ${DEV}p2 идут подряд - можно сжимать и объединять."
  ;;
verify)
  DEV=$(loopdev); [ -n "$DEV" ] || { echo "Тестовый диск не найден"; exit 1; }
  mkdir -p "$MNT"
  # файл данных ищем на любом разделе диска: после копирования/перемещения он оказывается в другом разделе
  FOUND=0; SEEN=0
  for P in "${DEV}"p*; do
    [ -b "$P" ] || continue
    mount -o ro "$P" "$MNT" 2>/dev/null || continue
    SEEN=$((SEEN+1))
    if [ -e "$MNT/data.bin" ]; then
      FOUND=1
      echo "Файл data.bin найден на $P"
      ( cd "$MNT" && sha256sum -c /var/tmp/suite_ui_test.sha ) && echo "ДАННЫЕ ЦЕЛЫ" || echo "!!! ДАННЫЕ ПОВРЕЖДЕНЫ (хэш не совпал)"
    fi
    umount "$MNT"
  done
  if [ "$FOUND" = 0 ]; then
    echo "Файла data.bin нет ни на одном из разделов (смонтировано для проверки: $SEEN)."
    echo "Если вы форматировали/стирали/удаляли раздел с данными, так и должно быть."
  fi
  ;;
wipe-table)
  DEV=$(loopdev); [ -n "$DEV" ] || { echo "Тестовый диск не найден"; exit 1; }
  for p in "${DEV}"p*; do [ -e "$p" ] && umount "$p" 2>/dev/null; done
  wipefs -a "$DEV" >/dev/null || exit 1      # убирает только подписи таблицы разделов (первичной и запасной GPT)
  blockdev --rereadpt "$DEV" 2>/dev/null; partprobe "$DEV" 2>/dev/null; udevadm settle; sleep 1
  echo "Таблица разделов стёрта на $DEV. Данные внутри разделов не тронуты."
  echo "Теперь: вкладка «Восстановление» → «Пропавший раздел» → выберите $DEV → «Искать разделы» → «Вернуть»."
  echo "После этого: sudo $0 verify"
  ;;
corrupt-gpt)
  DEV=$(loopdev); [ -n "$DEV" ] || { echo "Тестовый диск не найден"; exit 1; }
  for p in "${DEV}"p*; do [ -e "$p" ] && umount "$p" 2>/dev/null; done
  dd if=/dev/zero of="$DEV" bs=512 seek=1 count=1 conv=notrunc 2>/dev/null || exit 1
  partprobe "$DEV" 2>/dev/null; udevadm settle; sleep 1
  echo "Главная GPT на $DEV испорчена (запасная цела). Теперь: «Восстановление → Починка диска» → выберите тестовый диск."
  ;;
corrupt-ext4)
  DEV=$(loopdev); [ -n "$DEV" ] || { echo "Тестовый диск не найден"; exit 1; }
  P="${DEV}p1"; [ -b "$P" ] || { echo "Нет раздела $P"; exit 1; }
  umount "$P" 2>/dev/null
  dd if=/dev/zero of="$P" bs=1024 seek=1 count=1 conv=notrunc 2>/dev/null || exit 1
  echo "Суперблок ext4 на $P стёрт (резервные копии целы). Теперь: «Починка диска» → проверить → исправить, затем: sudo $0 verify"
  ;;
destroy)
  DEV=$(loopdev)
  mountpoint -q "$MNT" && umount "$MNT"
  if [ -n "$DEV" ]; then
    for p in "${DEV}"p*; do [ -e "$p" ] && umount "$p" 2>/dev/null; done
    losetup -d "$DEV"
  fi
  rm -f "$IMG" /var/tmp/suite_ui_test.sha; rmdir "$MNT" 2>/dev/null
  echo "Удалено."
  ;;
*) echo "Использование: sudo $0 create [ext4|ntfs] | wipe-table | verify | destroy"; exit 1;;
esac
