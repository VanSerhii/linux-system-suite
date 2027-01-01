<div align="center">

<img src="docs/images/banner-en.png" alt="Linux System Suite" width="100%">

<br>

[![Release](https://img.shields.io/github/v/release/VanSerhii/linux-system-suite?color=2563eb)](../../releases/latest)
[![CI](https://github.com/VanSerhii/linux-system-suite/actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)
![Languages](https://img.shields.io/badge/languages-10-4a86cf)
![GTK 4 and libadwaita](https://img.shields.io/badge/GTK_4-libadwaita-4a86cf)

**[Features](#features)** · **[Installation](#installation)** · **[Safety](#safety-and-privacy)** · **[FAQ](#faq)** · **[Русский](README.md)** · **[Download](../../releases/latest)** · **[YouTube](https://www.youtube.com/@VanSerhii)**

<a href="https://youtu.be/HsplH3XwY6U"><img src="docs/images/youtube-en.webp" alt="Video: Linux System Suite in 2 minutes" width="560"></a>

</div>

---

**Linux System Suite** is a care tool for Linux computers. System and disk health, cleanup, backups, partition
management and file recovery live in one window. It is written for everyday users: plain wording, hints at every step
and a confirmation before any risky action.

<table>
<tr>
<td width="25%" valign="top"><b>Everything in one window</b><br><sub>Disks, backups, recovery, cleanup and monitoring instead of a pile of separate utilities.</sub></td>
<td width="25%" valign="top"><b>Clear without preparation</b><br><sub>The "What happened?" guide tells you what to do, and the built-in help explains everything in plain words.</sub></td>
<td width="25%" valign="top"><b>Safe by default</b><br><sub>Confirmations, an operation queue, saved disk metadata and a protected system disk.</sub></td>
<td width="25%" valign="top"><b>No telemetry</b><br><sub>The program sends nothing by itself. Updates are checked only when you press the button.</sub></td>
</tr>
</table>

<p align="center">
  <img src="docs/images/shot-health-en.jpg" alt="System health" width="100%">
</p>

The interface is built with GTK 4 and libadwaita and looks like a native GNOME application. The program is meant for
Ubuntu, Linux Mint and Debian and is available in 10 languages: Russian, Ukrainian, English, German, Spanish, French,
Polish, Portuguese, Italian and Turkish.

## Features

<table>
<tr>
<td width="56%"><img src="docs/images/shot-health-en.jpg" alt="System health"></td>
<td width="44%" valign="middle">

### System health
The first thing you see on launch. A quick check that needs no administrator password: free space, memory, junk,
old kernels, startup apps, whether a restart is needed.

- An overall score and a list of what is worth fixing
- Live CPU and memory charts, temperature
- Disk health from SMART: wear, power-on hours, temperature
- A **"Fix everything"** button: safe junk cleanup. It first shows what will be deleted and how much, and waits for your confirmation

</td>
</tr>
<tr>
<td width="44%" valign="middle">

### Disk Manager
A map of disks and partitions that shows what is where and how much space is free.

- Create, resize, move, merge and split partitions
- Format, label, check for errors, TRIM, GPT ↔ MBR conversion
- USB flash drives: the program tells a flash drive, an external disk and a bootable stick apart, and protects them
- Every change goes into a **queue** and is applied only when you press the button
- The partition table can be rolled back from automatic snapshots

<sub>Shown on a test disk image.</sub>

</td>
<td width="56%"><img src="docs/images/shot-disk-manager-en.jpg" alt="Disk Manager"></td>
</tr>
<tr>
<td width="56%"><img src="docs/images/shot-backup-en.jpg" alt="Backups"></td>
<td width="44%" valign="middle">

### Backups and disk images
Copies of important folders to another disk or to the cloud.

- Version history: each new copy stores only what changed
- Schedule, compression and a password (AES-256); backups run on their own even when the program is closed
- Cloud: Google Drive, Yandex Disk, MEGA or your own FTP/SFTP server, with encryption
- Disk images: create, restore, clone disk to disk, open an image as a regular disk
- Integrity checks and restoring files from any version

</td>
</tr>
<tr>
<td width="44%" valign="middle">

### System cleanup
Frees space by removing only temporary and unneeded files. Personal files and program settings are never touched.

- Unneeded packages, downloaded installers, thumbnail cache
- Trash, old Snap versions, system logs
- The size of each category is shown **before** cleaning
- The confirmation dialog lists what will be removed, marked "cannot be undone" or "needs administrator password"

</td>
<td width="56%"><img src="docs/images/shot-cleanup-en.jpg" alt="System cleanup"></td>
</tr>
<tr>
<td width="56%"><img src="docs/images/shot-what-happened-en.jpg" alt="What happened?"></td>
<td width="44%" valign="middle">

### What happened?
A guide for common situations. Pick the closest one, or describe the problem in your own words.

- "I'm running out of disk space"
- "I deleted files by accident"
- "The computer is slow", "I'm worried about my disk"
- "A disk or partition has disappeared", "Something broke after an update"

The program explains what to do and in which order, and opens the right tool.

</td>
</tr>
</table>

### Recovery

<table>
<tr>
<td width="25%" valign="top"><b>Trash and deleted files</b><br><sub>Put a file back where it was. Search for files deleted past the Trash or lost after formatting.</sub></td>
<td width="25%" valign="top"><b>Lost partition</b><br><sub>Find lost partitions and return them to the partition table.</sub></td>
<td width="25%" valign="top"><b>Disk repair</b><br><sub>Check and fix the GPT table, the NTFS boot sector and the ext4 superblock.</sub></td>
<td width="25%" valign="top"><b>Rescuing a failing disk</b><br><sub>A copy of the disk to a file that skips unreadable areas, plus a surface check with SMART.</sub></td>
</tr>
</table>

While the program searches and reads data it **writes nothing** to the disk being examined. Changes (for example,
restoring a partition) are made only after your confirmation, and a copy of the partition table is saved first.

### All sections

| Group | Section | What it does |
|---|---|---|
| Overview | **System health** | Quick check, monitoring, "Fix everything" button |
| | **What happened?** | Guidance for common situations |
| Disks and data | **Disk Space** | Which folders take the most space; large files and duplicates (to Trash) |
| | **Disk Manager** | Partitions, formatting, operation queue and rollback |
| | **Backups** | Folder backups, disk images, cloning, cloud |
| | **Recovery** | Trash, deleted files, partitions, repair, rescuing a disk |
| System | **System Cleaner** | Safe space cleanup |
| | **Uninstaller** | APT, Flatpak and Snap programs with sizes; old kernels and package sources |
| | **Startup Apps** | What starts when you log in |
| | **RAM & Processes** | What uses memory and CPU |
| | **Activity Log** | What the program did and how it ended |
| | **About System** | Computer and system information |
| | **Help** | Detailed illustrated articles in 10 languages |

In addition: a top bar widget for GNOME and Cinnamon shows disks, load and the progress of operations without opening
the program, and warns when a disk overheats or its condition worsens.

## How the program protects your data

<p align="center">
  <img src="docs/images/flow-en.png" alt="Choose, see the result, confirm" width="100%">
</p>

- **Confirmation.** The dialog says what will happen and what it affects. Formatting, deleting or wiping a partition
  requires typing its name.
- **Trash instead of deletion.** Files you remove in "Large files" and "Duplicates" go to the Trash.
- **Copies before changes.** Before editing the partition table or repairing a disk, the program saves its metadata.
- **Protection of what matters.** The system disk, system folders and mounted partitions are protected from dangerous
  operations. macOS disks (APFS, HFS+) are opened read-only.
- **Log.** Every action is recorded, so you can see what the program did and when.

## Installation

Download `linux-system-suite_<version>_all.deb` from [Releases](../../releases/latest) and install it:

```bash
sudo apt install ./linux-system-suite_<version>_all.deb
```

The program appears in the application menu. Required components (GTK 4, libadwaita) and the recommended tools for
individual features (`smartmontools`, `testdisk`, `ddrescue`, `parted`, `rclone` and others) are installed with the
package. If a tool is missing, the program tells you and offers to install it.

| System | Status |
|---|---|
| Ubuntu 24.04 and 26.04 | checked automatically on every change |
| Linux Mint 22 | checked automatically on every change |
| Debian 13 | expected to work, not checked automatically |

GTK 4 and libadwaita 1.4 or newer are required.

**Updating** works the same way, with a newer package; backups, logs and settings are kept. The About section has an
update check button. **Removal:** `sudo apt remove linux-system-suite`.

You can verify the download with the checksums from the same release:

```bash
sha256sum -c SHA256SUMS.txt --ignore-missing
```

## Safety and privacy

- The program **sends nothing by itself**: no telemetry and no hidden network requests. Updates are checked only when
  you press the button; cloud backups run only if you have set them up.
- A bug report ("Report a problem") contains no personal data: you see it in full and send it yourself.
- Actions that need administrator rights ask for your password in the standard system dialog; the program neither sees
  nor stores it.
- The code is open: the logic (`core/`) is independent of GTK and covered by automated tests.

### Responsibility

The program tries to protect you from mistakes: it asks for confirmation, shows exactly what will change and saves disk
metadata. Even so, working with disks, partitions and files always carries risk, and the decisions are yours. Before
changing partitions, formatting or recovering data, back up what matters and read what the program is about to do.
It is provided "as is", without warranty (see the [license](LICENSE)).

## FAQ

<details>
<summary><b>The program asks for a password. Is that normal?</b></summary>

Yes. Disk operations, cleaning system files and installing packages run with administrator rights, and the system asks
for your password in its standard dialog. The program itself never sees or stores the password.
</details>

<details>
<summary><b>A file was deleted and it is not in the Trash. Can I get it back?</b></summary>

Open "Recovery" → "Deleted files". Do not write new data to that disk, and save what is found to a different disk. No
program can guarantee recovery, so keep important files in a backup.
</details>

<details>
<summary><b>A partition or disk does not open</b></summary>

Open "What happened?" → "A disk or partition has disappeared". Start with "Disk repair" (it writes nothing without your
confirmation), then try "Lost partition".
</details>

<details>
<summary><b>Can I keep using the computer while the program is busy?</b></summary>

Yes. Heavy operations run in the background, and progress is shown in the status bar and the queue panel. Just do not
unplug the disks the program is working with.
</details>

<details>
<summary><b>What about Windows and macOS disks?</b></summary>

NTFS, FAT32 and exFAT disks can be opened and maintained. Linux opens macOS disks (APFS and HFS+) read-only, which is
safer: change them in macOS itself.
</details>

<details>
<summary><b>Where are the logs if something goes wrong?</b></summary>

In `~/.local/state/linux-system-suite/jobs.log`. If you need help with a problem you can attach this file to an issue,
but look through it first: it may contain paths to your folders.
</details>

## Feedback

Found a bug or have an idea? The program has a **"Report a problem"** button that prepares a report without personal
data, which you can review and send yourself. You can also simply open an [issue](../../issues/new) on GitHub.

## Plans

No promises on dates: writing a bootable USB drive from an ISO image, automatic checks on Debian, a ready-made ISO with
the program included (a script and instructions exist, still experimental).

## For developers

```bash
python3 run.py                           # run from source
python3 -m pytest -q app core/tests      # tests (no GTK needed)
tools/build_deb.sh                       # build the .deb package
```

The logic (`core/`) is independent of GTK; the interface (`app/`) is a thin layer on top. Every change is checked in
GitHub Actions: tests on Ubuntu 24.04 / 26.04 and Linux Mint 22, package build and installation, window screenshots.
A release is created when a tag is pushed: `git tag v1.34 && git push origin v1.34`.

If you find the program useful, star the repository or [tell me what is missing](https://github.com/VanSerhii/linux-system-suite/issues).

## License

GPL-3.0-only with additional terms: [LICENSE](LICENSE), [ADDITIONAL-TERMS.txt](ADDITIONAL-TERMS.txt).
Author: [VanSerhii](https://github.com/VanSerhii). Videos about the program and other projects are on the [YouTube channel](https://www.youtube.com/@VanSerhii).

<sub>An independent project, not affiliated with any of the companies or products mentioned. All names belong to their
owners and are used only to indicate compatibility.</sub>
