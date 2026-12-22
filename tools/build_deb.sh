#!/bin/sh
# Собирает пакет linux-system-suite_<версия>_all.deb (запуск из корня проекта: tools/build_deb.sh [версия]).
# Установка: sudo apt install ./linux-system-suite_<версия>_all.deb
set -e
cd "$(dirname "$0")/.."
VER="${1:-1.32}"
PKG=linux-system-suite
APPID=io.github.vanserhii.SystemSuite
OUT="${OUT_DIR:-$(pwd)/..}"
ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT
LIB="$ROOT/usr/lib/$PKG"
mkdir -p "$LIB" "$ROOT/usr/bin" "$ROOT/usr/share/icons/hicolor/48x48/apps" "$ROOT/usr/share/icons/hicolor/128x128/apps" "$ROOT/usr/share/icons/hicolor/256x256/apps" "$ROOT/usr/share/applications" "$ROOT/usr/share/icons/hicolor/scalable/apps" "$ROOT/usr/share/doc/$PKG" "$ROOT/DEBIAN"
cp -r app core run.py "$LIB/"
rm -rf "$LIB/app/tests" "$LIB/core/tests"
echo "$VER" > "$LIB/core/VERSION"
find "$ROOT" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$ROOT" -name '*.pyc' -delete
cp README.txt "$ROOT/usr/share/doc/$PKG/README.txt"; cp packaging/NOTICE.txt "$ROOT/usr/share/doc/$PKG/NOTICE.txt"; cp packaging/copyright "$ROOT/usr/share/doc/$PKG/copyright"; cp ADDITIONAL-TERMS.txt LICENSE "$ROOT/usr/share/doc/$PKG/"
cp packaging/$APPID.desktop "$ROOT/usr/share/applications/"
cp packaging/$APPID.svg "$ROOT/usr/share/icons/hicolor/scalable/apps/"
for N in 48 128 256; do
  rsvg-convert -w $N -h $N packaging/$APPID.svg -o "$ROOT/usr/share/icons/hicolor/${N}x${N}/apps/$APPID.png"
done
cat > "$ROOT/usr/bin/$PKG" <<'LAUNCH'
#!/bin/sh
# Запуск ВСЕГДА системным python3 (в PATH может оказаться другой, без GTK). Ошибки запуска пишутся в launch.log.
LOGDIR="${XDG_STATE_HOME:-$HOME/.local/state}/linux-system-suite"
mkdir -p "$LOGDIR" 2>/dev/null
exec /usr/bin/python3 -B /usr/lib/linux-system-suite/run.py "$@" 2>>"$LOGDIR/launch.log"
LAUNCH
chmod 755 "$ROOT/usr/bin/$PKG"
SIZE=$(du -sk "$ROOT" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<CTL
Package: $PKG
Version: $VER
Section: utils
Priority: optional
Architecture: all
Maintainer: VanSerhii
Installed-Size: $SIZE
Depends: python3, python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.4), policykit-1 | polkitd
Recommends: rclone, parted, e2fsprogs, gdisk, ntfs-3g, dosfstools, fatresize, exfatprogs, udisks2, smartmontools, gddrescue, testdisk, libnotify-bin, python3-cryptography
Conflicts: ubuntu-system-suite, ubuntu-system-suite-vansergii
Replaces: ubuntu-system-suite, ubuntu-system-suite-vansergii
Description: Linux System Suite - system care and disk tools
 Disk space analyzer, cleaner, backups with versions, disk manager,
 file and partition recovery, disk images, surface check, startup apps
 and built-in help in 10 languages. Dangerous actions always ask for
 confirmation.
CTL
cat > "$ROOT/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
/usr/bin/python3 -m compileall -q /usr/lib/linux-system-suite >/dev/null 2>&1 || true
# Прежнее имя программы (ubuntu-system-suite): старые таймеры резервных копий указывают на прежний путь. Пока программа
# не откроется и не перепишет их сама, путь должен работать - оставляем ссылку.
if [ ! -e /usr/lib/ubuntu-system-suite ] || { [ -d /usr/lib/ubuntu-system-suite ] && [ ! -L /usr/lib/ubuntu-system-suite ] && ! dpkg -s ubuntu-system-suite >/dev/null 2>&1; }; then
  rm -rf /usr/lib/ubuntu-system-suite 2>/dev/null || true
  ln -s linux-system-suite /usr/lib/ubuntu-system-suite 2>/dev/null || true
fi
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
exit 0
POST
cat > "$ROOT/DEBIAN/prerm" <<'PRE'
#!/bin/sh
set -e
find /usr/lib/linux-system-suite -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
exit 0
PRE
cat > "$ROOT/DEBIAN/postrm" <<'POSTRM'
#!/bin/sh
set -e
case "$1" in remove|purge) [ -L /usr/lib/ubuntu-system-suite ] && rm -f /usr/lib/ubuntu-system-suite || true;; esac
exit 0
POSTRM
chmod 755 "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/prerm" "$ROOT/DEBIAN/postrm"
find "$ROOT" -type d -exec chmod 755 {} +
find "$LIB" -type f -exec chmod 644 {} +
dpkg-deb --root-owner-group --build "$ROOT" "$OUT/${PKG}_${VER}_all.deb" >/dev/null
echo "Готово: $OUT/${PKG}_${VER}_all.deb"
