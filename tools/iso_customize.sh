#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
#
# Устанавливает Linux System Suite и ВСЕ его компоненты внутрь образа системы (для сборки загрузочного ISO, например в Cubic).
# Запускается ТОЛЬКО внутри chroot образа (в Cubic: страница Terminal), от root, и не на вашей рабочей системе.
#
#   ./iso_customize.sh --yes-in-chroot /путь/к/linux-system-suite_X.XX_all.deb
#
# Переменные: WITH_APFS=0 - не собирать apfs-fuse (чтение дисков macOS), WITH_AUTOSTART=1 - запускать программу при входе в live-сессию.
set -euo pipefail

if [ "${1:-}" != "--yes-in-chroot" ] || [ -z "${2:-}" ]; then
  echo "Использование: $0 --yes-in-chroot /путь/к/linux-system-suite_X.XX_all.deb"
  echo "Скрипт ставит пакеты в систему, где запущен. Запускайте его только в chroot будущего образа."
  exit 2
fi
[ "$(id -u)" = 0 ] || { echo "Нужны права root (в chroot Cubic они уже есть)"; exit 1; }
DEB="$(readlink -f "$2")"
[ -f "$DEB" ] || { echo "Нет файла $DEB"; exit 1; }
case "$(dpkg-deb -f "$DEB" Package 2>/dev/null)" in linux-system-suite) ;; *) echo "Это не пакет linux-system-suite"; exit 1;; esac

export DEBIAN_FRONTEND=noninteractive
WITH_APFS="${WITH_APFS:-1}"
WITH_AUTOSTART="${WITH_AUTOSTART:-0}"

echo "== 1/5 Список пакетов"
apt-get update

echo "== 2/5 Компоненты (диски, файловые системы, восстановление, облако, шифрование)"
apt-get install -y --no-install-recommends \
  parted util-linux policykit-1 e2fsprogs gdisk ntfs-3g dosfstools exfatprogs udisks2 smartmontools \
  gddrescue testdisk rclone python3-cryptography hfsprogs flatpak fuse3 libnotify-bin \
  python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 cryptsetup xdg-utils ||
  apt-get install -y --no-install-recommends \
    parted util-linux e2fsprogs gdisk ntfs-3g dosfstools exfatprogs udisks2 smartmontools \
    gddrescue testdisk rclone python3-cryptography fuse3 libnotify-bin python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 cryptsetup xdg-utils

if [ "$WITH_APFS" = "1" ]; then
  echo "== 3/5 apfs-fuse (чтение дисков macOS), собирается из исходников"
  BUILD_PKGS="git cmake g++ make libfuse3-dev libbz2-dev zlib1g-dev libattr1-dev"
  apt-get install -y --no-install-recommends $BUILD_PKGS
  if ! command -v apfs-fuse >/dev/null; then
    T="$(mktemp -d)"
    ( cd "$T" && git clone --depth 1 --recursive https://github.com/sgan81/apfs-fuse.git src && cd src && mkdir -p build && cd build &&
      cmake -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_CXX_FLAGS="-include cstdint -include cstring -include cstdlib -Wno-error" .. &&
      make -j"$(nproc)" && install -m 0755 apfs-fuse /usr/local/bin/apfs-fuse ) || echo "apfs-fuse собрать не удалось: диски macOS будут только в режиме чтения без него"
    rm -rf "$T"
  fi
  apt-get purge -y git cmake g++ make libfuse3-dev libbz2-dev zlib1g-dev libattr1-dev || true
  apt-get autoremove -y || true
else
  echo "== 3/5 apfs-fuse пропущен (WITH_APFS=0)"
fi

echo "== 4/5 Программа"
apt-get install -y --install-recommends "$DEB"

# значок в панели избранного live-сессии GNOME (несуществующие названия система просто пропускает)
mkdir -p /etc/dconf/profile /etc/dconf/db/local.d
[ -f /etc/dconf/profile/user ] || printf 'user-db:user\nsystem-db:local\n' > /etc/dconf/profile/user
grep -q 'system-db:local' /etc/dconf/profile/user || echo 'system-db:local' >> /etc/dconf/profile/user
cat > /etc/dconf/db/local.d/50-linux-system-suite <<'DCONF'
[org/gnome/shell]
favorite-apps=['io.github.vanserhii.SystemSuite.desktop', 'org.gnome.Nautilus.desktop', 'org.gnome.Terminal.desktop', 'org.gnome.Ptyxis.desktop', 'firefox_firefox.desktop', 'firefox.desktop']
DCONF
dconf update 2>/dev/null || true

if [ "$WITH_AUTOSTART" = "1" ]; then
  mkdir -p /etc/xdg/autostart
  cat > /etc/xdg/autostart/linux-system-suite.desktop <<'AUTO'
[Desktop Entry]
Type=Application
Name=Linux System Suite
Exec=linux-system-suite
X-GNOME-Autostart-enabled=true
AUTO
fi

echo "== 5/5 Проверка и уборка"
dpkg -s linux-system-suite | grep -E '^(Package|Version|Status)'
python3 -I -c 'import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1"); from gi.repository import Adw; print("GTK/libadwaita: ok")'
for b in parted sgdisk ntfsresize mkfs.exfat smartctl ddrescue photorec rclone pkexec; do
  command -v "$b" >/dev/null && echo "ok  $b" || echo "НЕТ $b"
done
command -v apfs-fuse >/dev/null && echo "ok  apfs-fuse" || echo "--  apfs-fuse (не обязателен)"
apt-get clean
rm -rf /var/lib/apt/lists/* /tmp/* /root/.cache 2>/dev/null || true
echo "Готово. Возвращайтесь в мастер сборки образа."
