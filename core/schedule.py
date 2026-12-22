# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Расписание резервных копий через пользовательские таймеры systemd (работают, даже когда программа закрыта).

Для каждого задания создаются ~/.config/systemd/user/suite-backup-<id>.service и .timer. Служба запускает
`backup_cli.py scheduled <id>`: копия делается по ТЕКУЩИМ настройкам задания, результат пишется в журнал,
а по окончании показывается уведомление.
"""
from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import sys
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import actionlog
from . import backup as B
from . import backup_codec as C
from . import backup_jobs as J
from .cloud import CloudError

UNIT_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user")
MODES = ("off", "daily", "weekly", "custom")
REPEATS = ("once", "days", "monthly", "dates")
MAX_DATES = 120
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def default() -> Dict:
    return {"mode": "off", "hour": 3, "minute": 0, "dow": 0, "date": "", "repeat": "once", "every": 1, "dates": []}


def _date(s: str) -> Optional[datetime.date]:
    try:
        return datetime.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def normalize(s: Optional[Dict]) -> Dict:
    d = default()
    if isinstance(s, dict):
        if s.get("mode") in MODES:
            d["mode"] = s["mode"]
        for k, hi in (("hour", 23), ("minute", 59), ("dow", 6)):
            try:
                d[k] = max(0, min(hi, int(s.get(k, d[k]))))
            except (TypeError, ValueError):
                pass
        if s.get("repeat") in REPEATS:
            d["repeat"] = s["repeat"]
        try:
            d["every"] = max(1, min(365, int(s.get("every", 1))))
        except (TypeError, ValueError):
            pass
        d["date"] = s["date"] if _date(s.get("date", "")) else ""
        raw = s.get("dates")
        if isinstance(raw, (list, tuple)):
            d["dates"] = sorted({x for x in raw if isinstance(x, str) and _date(x)})[:MAX_DATES]
    return d


def future_dates(s: Dict, now: Optional[datetime.datetime] = None) -> List[str]:
    """Выбранные дни, в которые копия ещё сделается (сегодняшний - если время не прошло)."""
    now = now or datetime.datetime.now()
    s = normalize(s)
    out = []
    for x in s["dates"]:
        d = _date(x)
        if d and datetime.datetime(d.year, d.month, d.day, s["hour"], s["minute"]) > now:
            out.append(x)
    return out


def check(s: Optional[Dict], now: Optional[datetime.datetime] = None) -> Optional[str]:
    """Ключ проблемы своего расписания ('date' - не выбрана дата, 'past' - разовый запуск уже в прошлом) или None."""
    s = normalize(s)
    if s["mode"] != "custom":
        return None
    if s["repeat"] == "dates":
        if not s["dates"]:
            return "date"
        return None if future_dates(s, now) else "past"
    d = _date(s["date"])
    if d is None:
        return "date"
    if s["repeat"] == "once" and datetime.datetime(d.year, d.month, d.day, s["hour"], s["minute"]) <= (
            now or datetime.datetime.now()):
        return "past"
    return None


def on_calendar_all(s: Dict, now: Optional[datetime.datetime] = None) -> List[str]:
    """Все строки OnCalendar (для «выбранных дней» - по одной на день)."""
    s = normalize(s)
    if s["mode"] == "custom" and s["repeat"] == "dates":
        t = f"{s['hour']:02d}:{s['minute']:02d}:00"
        days = future_dates(s, now) or s["dates"][-1:] or [datetime.date.today().isoformat()]
        return [f"{x} {t}" for x in days]
    return [on_calendar(s)]


def on_calendar(s: Dict) -> str:
    s = normalize(s)
    t = f"{s['hour']:02d}:{s['minute']:02d}:00"
    if s["mode"] == "weekly":
        return f"{DAYS[s['dow']]} *-*-* {t}"
    if s["mode"] == "custom":
        if s["repeat"] == "dates":
            return on_calendar_all(s)[0]
        d = _date(s["date"]) or datetime.date.today()
        if s["repeat"] == "once":
            return f"{d.isoformat()} {t}"
        if s["repeat"] == "monthly":
            return f"*-*-{min(d.day, 28):02d} {t}"          # до 28-го: в коротких месяцах день существует всегда
    return f"*-*-* {t}"                                       # каждый день (для «каждые N дней» N проверяет сама программа)


def unit_base(job_id: str) -> str:
    safe = "".join(c for c in job_id if c.isalnum())
    return f"suite-backup-{safe}"


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def service_text(job: Dict, cli: str = J.CLI, python: str = "") -> str:
    py = python or ("/usr/bin/python3" if os.path.exists("/usr/bin/python3") else (shutil.which("python3") or sys.executable))
    name = job["name"].replace("\n", " ")
    return ("[Unit]\n"
            f"Description=Linux System Suite: резервная копия «{name}»\n\n"
            "[Service]\nType=oneshot\n"
            f"ExecStart={_q(py)} -I {_q(cli)} scheduled {_q(job['id'])}\n"
            "Nice=10\nIOSchedulingClass=idle\n")


def timer_text(job: Dict) -> str:
    return ("[Unit]\n"
            f"Description=Расписание копии «{job['name'].replace(chr(10), ' ')}»\n\n"
            "[Timer]\n"
            + "".join(f"OnCalendar={x}\n" for x in on_calendar_all(job.get("schedule"))) +
            "Persistent=true\nRandomizedDelaySec=60\n\n"
            "[Install]\nWantedBy=timers.target\n")


def _ctl(args: List[str], systemctl: str = "systemctl") -> Tuple[bool, str]:
    try:
        r = subprocess.run([systemctl, "--user"] + args, capture_output=True, text=True, timeout=30)
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


def apply(job: Dict, unit_dir: str = UNIT_DIR, systemctl: str = "systemctl") -> Tuple[bool, str]:
    """Создаёт/обновляет таймер задания или удаляет его, если расписание выключено."""
    if normalize(job.get("schedule"))["mode"] == "off":
        return remove(job["id"], unit_dir, systemctl)
    base = unit_base(job["id"])
    try:
        os.makedirs(unit_dir, exist_ok=True)
        with open(os.path.join(unit_dir, base + ".service"), "w", encoding="utf-8") as fh:
            fh.write(service_text(job))
        with open(os.path.join(unit_dir, base + ".timer"), "w", encoding="utf-8") as fh:
            fh.write(timer_text(job))
    except OSError as e:
        return False, str(e)
    ok, msg = _ctl(["daemon-reload"], systemctl)
    if not ok:
        return False, msg
    return _ctl(["enable", "--now", base + ".timer"], systemctl)


def refresh_all(jobs: List[Dict], unit_dir: str = UNIT_DIR, systemctl: str = "systemctl") -> List[str]:
    """Переписывает таймеры, в которых указан устаревший путь к программе (папку перенесли или поставили .deb).

    Задания без расписания и таймеры, уже указывающие на текущий путь, не трогаются. Возвращает id исправленных заданий."""
    fixed: List[str] = []
    for job in jobs or []:
        if normalize(job.get("schedule"))["mode"] == "off":
            continue
        path = os.path.join(unit_dir, unit_base(job["id"]) + ".service")
        try:
            with open(path, encoding="utf-8") as fh:
                if fh.read() == service_text(job):
                    continue
        except OSError:
            continue  # таймера нет вообще - пользователь его не создавал или удалил, не навязываем
        ok, _ = apply(job, unit_dir, systemctl)
        if ok:
            fixed.append(job["id"])
    return fixed


def remove(job_id: str, unit_dir: str = UNIT_DIR, systemctl: str = "systemctl") -> Tuple[bool, str]:
    base = unit_base(job_id)
    existed = any(os.path.exists(os.path.join(unit_dir, base + e)) for e in (".timer", ".service"))
    if not existed:
        return True, ""
    _ctl(["disable", "--now", base + ".timer"], systemctl)
    for e in (".timer", ".service"):
        try:
            os.remove(os.path.join(unit_dir, base + e))
        except OSError:
            pass
    return _ctl(["daemon-reload"], systemctl)


def next_run(job_id: str, systemctl: str = "systemctl") -> str:
    """Время следующего запуска, как его показывает systemd ('' если неизвестно)."""
    ok, out = _ctl(["show", unit_base(job_id) + ".timer", "-p", "NextElapseUSecRealtime", "--value"], systemctl)
    return out.strip() if ok and out.strip() and out.strip() != "n/a" else ""


def describe(s: Optional[Dict]) -> Tuple[str, Dict]:
    """(ключ перевода, параметры) краткого описания расписания для карточки."""
    s = normalize(s)
    t = f"{s['hour']:02d}:{s['minute']:02d}"
    if s["mode"] == "daily":
        return "bk_sch_daily", {"t": t}
    if s["mode"] == "weekly":
        return "bk_sch_weekly", {"t": t, "d": str(s["dow"])}
    if s["mode"] == "custom":
        if s["repeat"] == "dates":
            left = future_dates(s) or s["dates"]
            first = _date(left[0]) if left else None
            return "bk_sch_dates", {"n": str(len(left)), "date": first.strftime("%d.%m.%Y") if first else "-", "t": t}
        d = _date(s["date"]) or datetime.date.today()
        if s["repeat"] == "once":
            return "bk_sch_once", {"date": d.strftime("%d.%m.%Y"), "t": t}
        if s["repeat"] == "monthly":
            return "bk_sch_monthly", {"day": str(min(d.day, 28)), "t": t}
        return "bk_sch_days", {"n": str(s["every"]), "date": d.strftime("%d.%m.%Y"), "t": t}
    return "bk_sch_off", {}


def is_due(s: Optional[Dict], last_run_t: int = 0, today: Optional[datetime.date] = None) -> bool:
    """Для «каждые N дней» таймер срабатывает ежедневно, а копия делается, только когда прошло N дней и наступила дата начала."""
    s = normalize(s)
    if s["mode"] == "custom" and s["repeat"] == "dates":
        today = today or datetime.date.today()
        last = datetime.date.fromtimestamp(last_run_t) if last_run_t else None
        return any((_date(x) <= today) and (last is None or last < _date(x)) for x in s["dates"])   # в т.ч. пропущенный день
    if s["mode"] != "custom" or s["repeat"] != "days":
        return True
    today = today or datetime.date.today()
    start = _date(s["date"])
    if start and today < start:
        return False
    if last_run_t:
        return (today - datetime.date.fromtimestamp(last_run_t)).days >= s["every"]
    return True


# ---------- запуск по расписанию ----------
MSG = {
    "ru": {"ok": ("Резервная копия готова", "«{n}»: {f} файлов, новых данных {s}."),
           "fail": ("Резервная копия не удалась", "«{n}»: {e}"),
           "noid": ("Задание не найдено", "Задание {n} удалено или изменено."),
           "nopw": 'Не удалось открыть шифрование: пароль не сохранён или не подходит. Откройте задание и введите пароль заново.'},
    "uk": {"ok": ("Резервну копію створено", "«{n}»: {f} файлів, нових даних {s}."),
           "fail": ("Резервна копія не вдалася", "«{n}»: {e}"),
           "noid": ("Завдання не знайдено", "Завдання {n} видалено або змінено."),
           "nopw": 'Не вдалося відкрити шифрування: пароль не збережено або він не підходить. Відкрийте завдання й введіть пароль знову.'},
    "en": {"ok": ("Backup finished", "“{n}”: {f} files, {s} of new data."),
           "fail": ("Backup failed", "“{n}”: {e}"),
           "noid": ("Job not found", "Job {n} was deleted or changed."),
           "nopw": 'Could not unlock encryption: the password is not saved or is wrong. Open the job and enter the password again.'},
    "de": {"ok": ("Sicherung fertig", "„{n}“: {f} Dateien, {s} neue Daten."),
           "fail": ("Sicherung fehlgeschlagen", "„{n}“: {e}"),
           "noid": ("Auftrag nicht gefunden", "Auftrag {n} wurde gelöscht oder geändert."),
           "nopw": 'Verschlüsselung konnte nicht geöffnet werden: Das Passwort ist nicht gespeichert oder falsch. Öffnen Sie den Auftrag und geben Sie es erneut ein.'},
    "es": {"ok": ("Copia de seguridad lista", "«{n}»: {f} archivos, {s} de datos nuevos."),
           "fail": ("La copia de seguridad falló", "«{n}»: {e}"),
           "noid": ("Tarea no encontrada", "La tarea {n} se eliminó o cambió."),
           "nopw": 'No se pudo abrir el cifrado: la contraseña no está guardada o es incorrecta. Abra la tarea e introdúzcala de nuevo.'},
    "fr": {"ok": ("Sauvegarde terminée", "« {n} » : {f} fichiers, {s} de nouvelles données."),
           "fail": ("Échec de la sauvegarde", "« {n} » : {e}"),
           "noid": ("Tâche introuvable", "La tâche {n} a été supprimée ou modifiée."),
           "nopw": 'Impossible d’ouvrir le chiffrement : le mot de passe n’est pas enregistré ou est incorrect. Ouvrez la tâche et saisissez-le de nouveau.'},
    "pl": {"ok": ("Kopia zapasowa gotowa", "„{n}”: pliki: {f}, nowych danych {s}."),
           "fail": ("Kopia zapasowa nie powiodła się", "„{n}”: {e}"),
           "noid": ("Nie znaleziono zadania", "Zadanie {n} zostało usunięte lub zmienione."),
           "nopw": 'Nie udało się odblokować szyfrowania: hasło nie jest zapisane lub jest błędne. Otwórz zadanie i wpisz hasło ponownie.'},
    "pt": {"ok": ("Backup concluído", "“{n}”: {f} arquivos, {s} de dados novos."),
           "fail": ("O backup falhou", "“{n}”: {e}"),
           "noid": ("Tarefa não encontrada", "A tarefa {n} foi excluída ou alterada."),
           "nopw": 'Não foi possível abrir a criptografia: a senha não está salva ou está incorreta. Abra a tarefa e digite a senha novamente.'},
    "it": {"ok": ("Backup completato", "«{n}»: {f} file, {s} di dati nuovi."),
           "fail": ("Backup non riuscito", "«{n}»: {e}"),
           "noid": ("Attività non trovata", "L’attività {n} è stata eliminata o modificata."),
           "nopw": 'Impossibile aprire la cifratura: la password non è salvata o non è corretta. Apri l’attività e inseriscila di nuovo.'},
    "tr": {"ok": ("Yedekleme tamamlandı", "“{n}”: {f} dosya, {s} yeni veri."),
           "fail": ("Yedekleme başarısız oldu", "“{n}”: {e}"),
           "noid": ("Görev bulunamadı", "{n} görevi silindi veya değiştirildi."),
           "nopw": 'Şifreleme açılamadı: parola kayıtlı değil veya yanlış. Görevi açıp parolayı yeniden girin.'},
}
# Единицы размера в уведомлении (по языку); для остальных - латинские.
UNITS = {"ru": ("Б", "КБ", "МБ", "ГБ", "ТБ"), "uk": ("Б", "КБ", "МБ", "ГБ", "ТБ"),
         "fr": ("o", "Ko", "Mo", "Go", "To")}
UNITS_DEFAULT = ("B", "KB", "MB", "GB", "TB")


def _lang() -> str:
    from . import lang as L
    return L.detect(MSG)


def notify(title: str, body: str) -> None:
    exe = shutil.which("notify-send")
    if not exe:
        return
    try:
        subprocess.run([exe, "-a", "USS Backup", "-i", "drive-harddisk", "--hint=int:transient:1", title, body], timeout=15,
                       capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def _size(n: int, lang: str = "ru") -> str:
    units = UNITS.get(lang, UNITS_DEFAULT)
    v = float(n)
    for i, u in enumerate(units):
        if v < 1024 or i == len(units) - 1:
            return f"{v:.0f} {u}" if i < 2 else f"{v:.1f} {u}"
        v /= 1024
    return str(n)


def run_scheduled(job_id: str, jobs_path: str = J.PATH, log_path: str = actionlog.PATH,
                  notifier: Callable[[str, str], None] = notify, lang: str = "") -> int:
    """Выполняет резервную копию задания по его id. Возвращает код выхода (0 - успех)."""
    lang = lang or _lang()
    m = MSG[lang]
    job = next((j for j in J.load(jobs_path) if j.get("id") == job_id), None)
    if job is None:
        t, b = m["noid"]
        actionlog.add("schedule", t, "fail", job_id, log_path)
        notifier(t, b.format(n=job_id))
        return 1
    if not is_due(job.get("schedule"), int((job.get("last_run") or {}).get("t", 0))):
        return 0                                  # ещё не время (например, «каждые 3 дня»): тихо выходим
    sch = normalize(job.get("schedule"))
    once = sch["mode"] == "custom" and sch["repeat"] == "once"
    rc = _run_job(job, job_id, jobs_path, log_path, notifier, m, lang)
    if sch["mode"] == "custom" and sch["repeat"] == "dates":
        left = [x for x in sch["dates"] if _date(x) > datetime.date.today()]
        jobs = J.load(jobs_path)
        for j in jobs:
            if j.get("id") == job_id:
                j["schedule"] = dict(sch, dates=left, mode="custom" if left else "off")
                if left:
                    apply(j)                      # таймер без прошедших дней
        J.save(jobs, jobs_path)
        if not left:
            remove(job_id)
        return rc
    if once:                                      # разовый запуск выполнен - расписание выключается
        jobs = J.load(jobs_path)
        for j in jobs:
            if j.get("id") == job_id:
                j["schedule"] = dict(sch, mode="off")
        J.save(jobs, jobs_path)
        remove(job_id)
    return rc


def _run_job(job, job_id, jobs_path, log_path, notifier, m, lang: str = "ru") -> int:
    why = J.validate(job)
    try:
        if why:
            raise ValueError(why)
        pw = None
        if job.get("encrypt"):                     # пароль берётся из сохранённого (его нужно было «запомнить»)
            pw = J.load_password(job_id)
            if not pw:
                raise C.NeedPassword("")
        st = B.Stats()
        if job.get("dest"):
            st = B.run_backup(job["sources"], job["dest"], job["name"], job.get("excludes"), int(job.get("keep", 10)),
                              comp=job.get("comp", "none"), password=pw)
        cl = job.get("cloud") or {}
        if cl.get("on"):                           # дублирование в облако (rclone): пароль шифрования берётся из сохранённого
            from . import cloud as K
            from . import cloud_run as CR
            cpw = K.load_password(job_id) if cl.get("encrypt") else ""
            if cl.get("encrypt") and not cpw:
                raise C.NeedPassword("")
            st.errors = list(st.errors) + CR.backup(job, cpw)["errors"]
    except (ValueError, OSError, CloudError) as e:
        if isinstance(e, (C.NeedPassword, C.WrongPassword)):
            e = m["nopw"]
        t, b = m["fail"]
        actionlog.add("schedule", f"{job['name']}: {t}", "fail", str(e), log_path)
        notifier(t, b.format(n=job["name"], e=e))
        return 1
    t, b = m["ok"]
    jobs = J.load(jobs_path)
    for j in jobs:
        if j.get("id") == job_id:
            j["last_run"] = {"t": int(time.time()), "files": st.files, "new": st.new_bytes, "total": st.total_bytes,
                             "errors": len(st.errors)}
    J.save(jobs, jobs_path)
    detail = f"{st.files} файлов, новых {_size(st.new_bytes)}" + (f", пропущено {len(st.errors)}" if st.errors else "")
    actionlog.add("schedule", f"{job['name']}: {t}", "ok" if not st.errors else "info", detail, log_path)
    notifier(t, b.format(n=job["name"], f=st.files, s=_size(st.new_bytes, lang)))
    return 0
