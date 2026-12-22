#!/bin/bash
# Только чтение: показывает состояние тестового диска и последние записи журнала операций.
IMG=/var/tmp/suite_ui_test.img
export LC_ALL=C
DEV=$(losetup -j "$IMG" 2>/dev/null | head -n1 | cut -d: -f1)
echo "== loop: ${DEV:-не найден}"
[ -n "$DEV" ] && {
  echo "== lsblk"; lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS "$DEV"
  echo "== parted (таблица разделов)"; sudo parted -s "$DEV" unit B print free 2>&1
  for p in "${DEV}"p*; do [ -e "$p" ] && {
    echo "== $p: монтирован?"; findmnt -rn -S "$p" || echo "нет"
    echo "== ntfsfix -n $p"; sudo ntfsfix -n "$p" 2>&1 | tail -6
    echo "== ntfsresize -i $p (размер ФС и раздела)"; sudo ntfsresize -i -f "$p" 2>&1 | grep -iE "volume size|device size|error|mounted" ; }; done
}
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/linux-system-suite/jobs.log"
echo "== журнал операций ($LOG), последние 60 строк"
tail -n 60 "$LOG" 2>/dev/null || echo "(журнала ещё нет - он ведётся с этой версии)"
