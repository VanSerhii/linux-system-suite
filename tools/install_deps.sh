#!/bin/sh
# Устанавливает все компоненты, которые использует Linux System Suite.
# Запуск: sudo ./tools/install_deps.sh
set -e
[ "$(id -u)" = 0 ] || { echo 'Запустите через sudo'; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update || true
apt-get install -y --no-install-recommends parted util-linux policykit-1 e2fsprogs gdisk ntfs-3g dosfstools exfatprogs udisks2 smartmontools gddrescue testdisk rclone python3-cryptography hfsprogs flatpak git cmake g++ make fuse3 libfuse3-dev libbz2-dev zlib1g-dev libattr1-dev
command -v apfs-fuse >/dev/null || ( T=$(mktemp -d) && cd "$T" && git clone --depth 1 --recursive https://github.com/sgan81/apfs-fuse.git src && cd src && mkdir -p build && cd build && cmake -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_CXX_FLAGS="-include cstdint -include cstring -include cstdlib -Wno-error" .. && make -j"$(nproc)" && install -m 0755 apfs-fuse /usr/local/bin/apfs-fuse && cd / && rm -rf "$T" )
echo 'Готово'
