# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Запуск резервного копирования отдельным процессом (его можно остановить, прогресс идёт строками в вывод).

python3 -I backup_cli.py <backup|verify|restore> '<JSON-параметры>'
python3 -I backup_cli.py scheduled <id задания>   (запуск по расписанию, результат в журнал и уведомление)
Вывод: PROGRESS n, STAT ..., ERR текст, PROB текст, VERIFIED n, SNAP путь, RC=<код>.
"""
import json
import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import backup as B  # noqa: E402
from core import backup_codec as C  # noqa: E402
from core import backup_jobs as J  # noqa: E402

_stop = [False]


def _on_term(*_a):
    _stop[0] = True


def _progress():
    last = [-1]

    def cb(done, total, _key=None):
        pct = min(100, done * 100 // total) if total else 100
        if pct != last[0]:
            last[0] = pct
            print(f"PROGRESS {pct}", flush=True)
    return cb


def _info():
    """Строка «INFO файлов всего секунд_до_конца байт_в_секунду» для окна: сколько файлов передано и сколько осталось."""
    last = [None]

    def cb(d):
        v = (d["files"], d["files_total"], d["eta"], d["speed"] // 1024)
        if v != last[0]:
            last[0] = v
            print(f"INFO {d['files']} {d['files_total']} {d['eta']} {d['speed']}", flush=True)
    return cb


def _cloud(cmd, args, pw, cancel):
    """Облачные команды (rclone): cloud-backup, cloud-restore, cloud-versions, cloud-test. Пароль шифрования - файлом или сохранённый."""
    from core import cloud as K
    from core import cloud_run as CR
    job = args.get("job") or {}
    try:
        cpw = pw if pw is not None else ((K.load_password(job.get("id", "")) if (job.get("cloud") or {}).get("encrypt") else "") or "")
        if cmd.startswith("cloud-image"):
            cpw = pw or ""
        if cmd == "cloud-backup":
            r = CR.backup(job, cpw, _progress(), cancel, info=_info())
            print(f"SNAP {r['stamp']}")
            print(f"PRUNED {len(r['pruned'])}")
            for e in r["errors"][:50]:
                print("ERR " + e)
        elif cmd == "cloud-restore":
            for e in CR.restore(job, cpw, args["dest"], args.get("sub", "current"), _progress(), cancel, info=_info())[:50]:
                print("ERR " + e)
        elif cmd == "cloud-versions":
            for v in CR.list_versions(job, cpw):
                print("VER " + v)
        elif cmd in ("cloud-image-up", "cloud-image-list", "cloud-image-down"):
            from core import cloud_images as CI
            c = args.get("cloud") or {}
            if cmd == "cloud-image-up":
                for e in CI.upload(c, cpw, args["path"], _progress(), cancel, info=_info())[:50]:
                    print("ERR " + e)
            elif cmd == "cloud-image-list":
                for i in CI.list_images(c, cpw):
                    print(f"IMG {i['size']} {i['name']}")
            else:
                print("FILE " + CI.download(c, cpw, args["name"], args["dest"], _progress(), cancel, info=_info()))
        elif cmd == "cloud-test":
            why = CR.test_account(args["account"])
            print("OK" if not why else "ERR " + why)
            print("RC=0" if not why else "RC=1")
            return 0 if not why else 1
        else:
            print("RC=2")
            return 2
    except CR.Cancelled:
        print("CANCELLED")
        print("RC=130")
        return 130
    except K.CloudError as e:
        print("ERR " + str(e).replace("\n", " "))
        print("RC=1")
        return 1
    print("RC=0")
    return 0


def main(argv):
    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)
    if len(argv) < 3:
        print("RC=2")
        return 2
    if argv[1] == "scheduled":                      # запуск по расписанию: python3 -I backup_cli.py scheduled <id задания>
        from core import schedule
        return schedule.run_scheduled(argv[2])
    cmd, args = argv[1], json.loads(argv[2])
    cancel = lambda: _stop[0]  # noqa: E731
    pw = J.read_pwfile(args["pwfile"]) if args.get("pwfile") else None       # пароль приходит файлом, не в командной строке
    try:
        if cmd == "backup":
            st = B.run_backup(args["sources"], args["dest"], args["name"], args.get("excludes"), int(args.get("keep", 10)),
                              _progress(), cancel, comp=args.get("comp", "none"), password=pw)
            print(f"SNAP {st.path}")
            print(f"STAT {st.files} {st.total_bytes} {st.new_bytes} {st.linked} {st.stored_bytes}")
            for e in st.errors[:50]:
                print("ERR " + e.replace("\n", " "))
        elif cmd == "verify":
            n, probs = B.verify(args["snap"], bool(args.get("deep", True)), _progress(), cancel, password=pw)
            print(f"VERIFIED {n}")
            for p in probs[:50]:
                print("PROB " + p.replace("\n", " "))
            print("RC=0" if not probs else "RC=1")
            return 0
        elif cmd == "restore":
            st = B.restore(args["snap"], args["target"], args.get("sub", ""), _progress(), cancel, password=pw)
            print(f"STAT {st.files} {st.total_bytes} {st.new_bytes} 0")
            for e in st.errors[:50]:
                print("ERR " + e.replace("\n", " "))
        elif cmd.startswith("cloud-"):
            return _cloud(cmd, args, pw, cancel)
        else:
            print("RC=2")
            return 2
    except B.Cancelled:
        print("CANCELLED")
        print("RC=130")
        return 130
    except (C.WrongPassword, C.NeedPassword):
        print("BADPASS")
        print("RC=1")
        return 1
    except (ValueError, OSError) as e:
        print("ERR " + str(e).replace("\n", " "))
        print("RC=1")
        return 1
    print("RC=0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
