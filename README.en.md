<div align="center">

<img src="docs/images/banner-en.png" alt="Linux System Suite" width="100%">

<br>

[![Release](https://img.shields.io/github/v/release/VanSerhii/linux-system-suite?color=2563eb)](../../releases/latest)
[![CI](https://github.com/VanSerhii/linux-system-suite/actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)
![GTK 4 and libadwaita](https://img.shields.io/badge/GTK_4-libadwaita-4a86cf)

[Русский](README.md) · **English** · [Download](../../releases/latest)

</div>

---

**Linux System Suite** is a care tool for Linux computers. System and disk health, cleanup, backups, partition
management and file recovery live in one window. It is written for everyday users: plain wording, hints at every step
and a confirmation before any risky action.

The interface is built with GTK 4 and libadwaita, so it looks and behaves like a native GNOME application.
It is available in 10 languages and has built-in help.

<p align="center">
  <img src="docs/screenshots/en/health.png" alt="System health" width="92%">
</p>

## Features

<table>
<tr>
<td width="50%" valign="top">

### System health
A quick check that needs no administrator password: space, memory, junk, old kernels, startup apps. CPU and memory
charts, temperature, disk health (SMART). The **"Fix everything"** button offers to safely clean up junk: it shows what
will be deleted and how much, and waits for your confirmation.

</td>
<td width="50%" valign="top">

### What happened?
A guide for common situations: "no free space", "I deleted files by accident", "the computer is slow", "I'm worried
about my disk". It explains what to do and in which order, and takes you to the right tool.

</td>
</tr>
<tr>
<td valign="top">

### Disk Manager
A map of disks and partitions: create, resize, move, merge and split, format, label, check, TRIM, GPT ↔ MBR
conversion. It also works with USB flash drives, bootable ones included. Changes are queued first and applied only
when you press the button; the partition table can be rolled back.

</td>
<td valign="top">

### Backups and disk images
Folder backups to another disk or the cloud, with versions, a schedule, compression and a password.
Disk images: create, restore, clone disk to disk, open an image as a regular disk.

</td>
</tr>
<tr>
<td valign="top">

### Recovery
Trash, deleted files, lost partitions, partition table and file system repair, a rescue copy of a failing disk,
surface check. The disk being examined is left untouched.

</td>
<td valign="top">

### Cleanup and programs
Unneeded packages, downloaded installers, thumbnail cache, Trash, old Snap versions, logs, with the size of each
category shown before anything is removed. An uninstaller for APT, Flatpak and Snap, plus kernel and package source
management.

</td>
</tr>
</table>

Also: disk space analysis (largest folders, big files, duplicates), startup apps, RAM and processes, an activity log,
system information and a GNOME top bar widget.

## Screenshots

<table>
<tr>
<td width="50%"><img src="docs/screenshots/en/disk-manager.png" alt="Disk Manager"><br><sub><b>Disk Manager.</b> Partition map and operation queue.</sub></td>
<td width="50%"><img src="docs/screenshots/en/backup.png" alt="Backups"><br><sub><b>Backups and disk images.</b></sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/en/cleanup.png" alt="System cleanup"><br><sub><b>System cleanup.</b> You see what will be removed and how much.</sub></td>
<td><img src="docs/screenshots/en/what-happened.png" alt="What happened?"><br><sub><b>What happened?</b> Guidance for common situations.</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/en/uninstaller.png" alt="Uninstaller" width="50%"><br><sub><b>Uninstaller.</b> APT, Flatpak and Snap programs with sizes.</sub></td>
</tr>
</table>

<sub>Screenshots are generated automatically in GitHub Actions; Disk Manager is shown on a test disk image.</sub>

## Installation

Download `linux-system-suite_<version>_all.deb` from [Releases](../../releases/latest) and install it:

```bash
sudo apt install ./linux-system-suite_<version>_all.deb
```

The program appears in the application menu. Required components (GTK 4, libadwaita) and the recommended tools for
individual features (`smartmontools`, `testdisk`, `ddrescue`, `parted` and others) are installed with the package.
If a tool is missing, the program tells you and offers to install it.

| System | Status |
|---|---|
| Ubuntu 24.04 and 26.04 | checked automatically on every change |
| Linux Mint 22 | checked automatically on every change |
| Debian 13 | expected to work, not checked automatically |

**Updating** works the same way, with a newer package; backups, logs and settings are kept. The program has an update
check button in the About section; it runs only when you press it. **Removal:** `sudo apt remove linux-system-suite`.

You can verify the download with the checksums from the same release:

```bash
sha256sum -c SHA256SUMS.txt --ignore-missing
```

## Safety and privacy

- Anything that changes disks or deletes data runs only after confirmation. Formatting, deleting or wiping a partition
  requires typing its name. The system disk is protected from dangerous operations.
- Disk metadata is saved before repairs; the partition table can be rolled back.
- Files are sent to the Trash where possible.
- The program sends nothing by itself: no telemetry, and updates are checked only when you press the button.
  A bug report contains no personal data and is sent only manually.

## Responsibility

The program tries to protect you from mistakes: it asks for confirmation, shows exactly what will change and saves disk
metadata. Even so, working with disks, partitions and files always carries risk, and the decisions are yours. Before
changing partitions, formatting or recovering data, back up what matters and read what the program is about to do.
It is provided "as is", without warranty (see the [license](LICENSE)).

## Feedback

Found a bug or have an idea? The program has a **"Report a problem"** button that prepares a report without personal
data, which you can review and send yourself. You can also simply open an [issue](../../issues/new) on GitHub.

## For developers

```bash
python3 run.py                           # run from source
python3 -m pytest -q app core/tests      # tests (no GTK needed)
tools/build_deb.sh                       # build the .deb package
```

The logic (`core/`) is independent of GTK and covered by tests; the interface (`app/`) is a thin layer on top.
Every change is checked in GitHub Actions: tests on Ubuntu 24.04 / 26.04 and Linux Mint 22, package build and
installation, window screenshots. A release is created when a tag is pushed: `git tag v1.34 && git push origin v1.34`.

## License

GPL-3.0-only with additional terms: [LICENSE](LICENSE), [ADDITIONAL-TERMS.txt](ADDITIONAL-TERMS.txt).
Author: [VanSerhii](https://github.com/VanSerhii).

<sub>An independent project, not affiliated with any of the companies or products mentioned. All names belong to their
owners and are used only to indicate compatibility.</sub>
