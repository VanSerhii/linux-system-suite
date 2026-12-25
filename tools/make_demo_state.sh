#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
# Демонстрационное окружение для снимков окон. Запускается ТОЛЬКО в GitHub Actions (на своём компьютере не запускать):
# создаёт файл-образ диска с разделами и немного кэша, чтобы окна выглядели как у обычного пользователя.
# Трогает только свой образ /var/tmp/lss-demo.img, loop-устройство, которое сам создал, и ~/.cache/thumbnails.
# Печатает путь loop-устройства (последняя строка).
set -eu
[ "${GITHUB_ACTIONS:-}" = "true" ] || { echo "Только для GitHub Actions" >&2; exit 1; }
IMG=/var/tmp/lss-demo.img
truncate -s 120G "$IMG"
DEV=$(sudo losetup -fP --show "$IMG")
sudo parted -s "$DEV" mklabel gpt \
  mkpart EFI fat32 1MiB 513MiB set 1 esp on \
  mkpart Ubuntu ext4 513MiB 60GiB \
  mkpart Данные ntfs 60GiB 100GiB
sudo partprobe "$DEV"; sudo udevadm settle; sleep 1
sudo mkfs.vfat -F 32 -n EFI "${DEV}p1" >/dev/null
sudo mkfs.ext4 -F -q -L Ubuntu "${DEV}p2"
sudo mkfs.ntfs -F -Q -L Data "${DEV}p3" >/dev/null 2>&1
for n in 1 2 3; do sudo mkdir -p "/mnt/demo$n"; done
sudo mount "${DEV}p1" /mnt/demo1
sudo mount "${DEV}p2" /mnt/demo2
sudo mount -t ntfs3 "${DEV}p3" /mnt/demo3 2>/dev/null || sudo mount "${DEV}p3" /mnt/demo3
sudo fallocate -l 90M /mnt/demo1/efi.bin 2>/dev/null || true
sudo fallocate -l 21G /mnt/demo2/system.bin 2>/dev/null || true
sudo fallocate -l 17G /mnt/demo3/files.bin 2>/dev/null || sudo truncate -s 17G /mnt/demo3/files.bin
# немного кэша миниатюр, чтобы «Исправить всё» было что предложить
mkdir -p "$HOME/.cache/thumbnails/large"
for i in $(seq 1 300); do fallocate -l 4M "$HOME/.cache/thumbnails/large/t$i.png"; done
echo "$DEV"
