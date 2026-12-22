import os
import stat
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import actionlog as A  # noqa: E402
from core import backup as B  # noqa: E402
from core import backup_jobs as J  # noqa: E402
from core import schedule as S  # noqa: E402


def test_normalize_and_calendar():
    assert S.normalize(None) == S.default()
    n = S.normalize({"mode": "weekly", "hour": 99, "minute": "7", "dow": -3})
    assert (n["mode"], n["hour"], n["minute"], n["dow"]) == ("weekly", 23, 7, 0)
    assert S.on_calendar({"mode": "daily", "hour": 3, "minute": 5}) == "*-*-* 03:05:00"
    assert S.on_calendar({"mode": "weekly", "hour": 21, "minute": 30, "dow": 4}) == "Fri *-*-* 21:30:00"
    assert S.describe({"mode": "daily", "hour": 3, "minute": 0}) == ("bk_sch_daily", {"t": "03:00"})
    assert S.describe({"mode": "bad"})[0] == "bk_sch_off"


def test_unit_texts():
    job = {"id": "ab12/../x", "name": "Мои 100% файлы", "schedule": {"mode": "daily", "hour": 4, "minute": 0}}
    assert S.unit_base(job["id"]) == "suite-backup-ab12x"                # в имя юнита попадают только буквы и цифры
    svc = S.service_text(job, cli="/home/u/step 12/core/backup_cli.py", python="/usr/bin/python3")
    assert 'ExecStart="/usr/bin/python3" -I "/home/u/step 12/core/backup_cli.py" scheduled "ab12/../x"' in svc
    tm = S.timer_text(job)
    assert "OnCalendar=*-*-* 04:00:00" in tm and "Persistent=true" in tm and "WantedBy=timers.target" in tm


def _fake_ctl(tmp_path):
    f = tmp_path / "fakectl"
    log = tmp_path / "ctl.log"
    f.write_text(f"#!/bin/sh\necho \"$@\" >> {log}\n[ \"$2\" = show ] && echo 'Fri 2026-12-18 04:00:00 CET'\nexit 0\n")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return str(f), log


def test_apply_and_remove(tmp_path):
    ctl, log = _fake_ctl(tmp_path)
    ud = str(tmp_path / "units")
    job = {"id": "abc", "name": "Копия", "schedule": {"mode": "daily", "hour": 3, "minute": 30}}
    ok, _ = S.apply(job, ud, ctl)
    assert ok and os.path.exists(f"{ud}/suite-backup-abc.timer") and os.path.exists(f"{ud}/suite-backup-abc.service")
    calls = log.read_text().splitlines()
    assert "--user daemon-reload" in calls and "--user enable --now suite-backup-abc.timer" in calls
    assert S.next_run("abc", ctl) == "Fri 2026-12-18 04:00:00 CET"
    job["schedule"]["mode"] = "off"                                            # выключили - таймер удаляется
    ok, _ = S.apply(job, ud, ctl)
    assert ok and not os.path.exists(f"{ud}/suite-backup-abc.timer")
    assert any("disable --now suite-backup-abc.timer" in c for c in log.read_text().splitlines())
    assert S.remove("нет-такого", ud, ctl) == (True, "")


def test_run_scheduled_success_and_failure(tmp_path):
    src = tmp_path / "docs"
    src.mkdir()
    (src / "a.txt").write_text("привет")
    dest = tmp_path / "bk"
    dest.mkdir()
    jp, lp = str(tmp_path / "jobs.json"), str(tmp_path / "log.jsonl")
    job = J.new_job("Доки", [str(src)], str(dest), 3, [])
    J.save([job], jp)
    sent = []
    rc = S.run_scheduled(job["id"], jp, lp, lambda t, b: sent.append((t, b)), "ru")
    assert rc == 0 and sent[0][0] == "Резервная копия готова" and "Доки" in sent[0][1]
    assert os.listdir(dest / "Доки")
    lr = J.load(jp)[0]["last_run"]
    assert lr["files"] == 1
    assert A.read(path=lp)[0]["status"] == "ok"
    # источник пропал - ошибка в журнале и уведомление, программа не падает
    (src / "a.txt").unlink()
    src.rmdir()
    rc = S.run_scheduled(job["id"], jp, lp, lambda t, b: sent.append((t, b)), "en")
    assert rc == 1 and sent[-1][0] == "Backup failed"
    assert A.read(path=lp)[0]["status"] == "fail"
    assert S.run_scheduled("нет", jp, lp, lambda t, b: sent.append((t, b)), "uk") == 1
    assert A.read(path=lp)[0]["status"] == "fail"


def test_custom_schedule():
    import datetime as dt
    c = {"mode": "custom", "hour": 21, "minute": 5, "date": "2027-03-09", "repeat": "once", "every": 3}
    assert S.on_calendar(c) == "2027-03-09 21:05:00"
    assert S.on_calendar(dict(c, repeat="monthly")) == "*-*-09 21:05:00"
    assert S.on_calendar(dict(c, repeat="monthly", date="2027-03-31")) == "*-*-28 21:05:00"
    assert S.on_calendar(dict(c, repeat="days")) == "*-*-* 21:05:00"
    assert S.describe(c) == ("bk_sch_once", {"date": "09.03.2027", "t": "21:05"})
    assert S.describe(dict(c, repeat="days"))[0] == "bk_sch_days" and S.describe(dict(c, repeat="monthly"))[1]["day"] == "9"
    assert S.normalize({"mode": "custom", "date": "мусор", "every": 9999, "repeat": "x"})["date"] == ""
    assert S.normalize(c)["every"] == 3 and S.normalize({"every": 9999})["every"] == 365
    now = dt.datetime(2027, 3, 9, 12, 0)
    assert S.check(dict(c, date=""), now) == "date"
    assert S.check(c, now) is None and S.check(dict(c, hour=11), now) == "past" and S.check(dict(c, date="2027-03-08"), now) == "past"
    assert S.check(dict(c, repeat="days", date="2020-01-01"), now) is None        # повторяющееся может начинаться и в прошлом
    assert S.check({"mode": "daily"}, now) is None


def test_every_n_days_due():
    import datetime as dt
    c = {"mode": "custom", "date": "2027-03-01", "repeat": "days", "every": 3, "hour": 3, "minute": 0}
    d = dt.date
    ts = lambda x: int(dt.datetime(x.year, x.month, x.day, 3).timestamp())  # noqa: E731
    assert not S.is_due(c, 0, d(2027, 2, 28))                       # дата начала ещё не наступила
    assert S.is_due(c, 0, d(2027, 3, 1))                            # первый запуск в день начала
    assert not S.is_due(c, ts(d(2027, 3, 1)), d(2027, 3, 3))        # прошло 2 дня из 3
    assert S.is_due(c, ts(d(2027, 3, 1)), d(2027, 3, 4))
    assert S.is_due({"mode": "daily"}, ts(d(2027, 3, 1)), d(2027, 3, 1))


def test_run_scheduled_skips_when_not_due_and_once_turns_off(tmp_path):
    import datetime as dt
    src = tmp_path / "s"
    src.mkdir()
    (src / "a").write_text("x")
    dest = tmp_path / "bk"
    dest.mkdir()
    jp, lp = str(tmp_path / "j.json"), str(tmp_path / "l.jsonl")
    job = J.new_job("Т", [str(src)], str(dest), 3, [])
    job["schedule"] = {"mode": "custom", "repeat": "days", "every": 5, "date": "2999-01-01", "hour": 1, "minute": 0}
    J.save([job], jp)
    sent = []
    assert S.run_scheduled(job["id"], jp, lp, lambda t, b: sent.append(t), "ru") == 0
    assert sent == [] and A.read(path=lp) == [] and not os.listdir(dest)        # не время - ни копии, ни шума
    job["schedule"] = {"mode": "custom", "repeat": "once", "every": 1, "date": dt.date.today().isoformat(), "hour": 1, "minute": 0}
    J.save([job], jp)
    assert S.run_scheduled(job["id"], jp, lp, lambda t, b: sent.append(t), "ru") == 0
    assert len(sent) == 1 and J.load(jp)[0]["schedule"]["mode"] == "off"       # разовое расписание выключилось


def test_refresh_all_fixes_only_stale_timers(tmp_path):
    fake = tmp_path / "systemctl"
    fake.write_text("#!/bin/sh\necho \"$@\" >> %s\nexit 0\n" % (tmp_path / "log"))
    fake.chmod(0o755)
    unit_dir = str(tmp_path / "units")
    os.makedirs(unit_dir)
    sched = {"mode": "daily", "time": "03:00"}
    jobs = [{"id": "a1", "name": "A", "schedule": sched}, {"id": "b2", "name": "B", "schedule": sched},
            {"id": "c3", "name": "C", "schedule": {"mode": "off"}}, {"id": "d4", "name": "D", "schedule": sched}]
    # a1 - актуальный, b2 - устаревший путь, c3 - расписание выключено, d4 - таймера нет совсем
    (tmp_path / "units" / (S.unit_base("a1") + ".service")).write_text(S.service_text(jobs[0]))
    (tmp_path / "units" / (S.unit_base("b2") + ".service")).write_text(S.service_text(jobs[1], cli="/old/path/backup_cli.py"))
    fixed = S.refresh_all(jobs, unit_dir, str(fake))
    assert fixed == ["b2"]
    assert (tmp_path / "units" / (S.unit_base("b2") + ".service")).read_text() == S.service_text(jobs[1])
    assert not (tmp_path / "units" / (S.unit_base("d4") + ".service")).exists()


def test_scheduled_encrypted_job_uses_saved_password(tmp_path, monkeypatch):
    from core import backup_codec as C
    if not C.have_crypto():
        return
    monkeypatch.setattr(J, "PW_DIR", str(tmp_path / "keys"))
    src = tmp_path / "docs"
    src.mkdir()
    (src / "a.txt").write_text("привет")
    jp, lp = str(tmp_path / "jobs.json"), str(tmp_path / "log.jsonl")
    job = J.new_job("Секрет", [str(src)], str(tmp_path / "bk"), 3, [], comp="zlib", encrypt=True, remember=True)
    J.save([job], jp)
    sent = []
    # пароль не сохранён - ошибка с понятным текстом, ничего не копируется
    assert S.run_scheduled(job["id"], jp, lp, lambda t, b: sent.append((t, b)), "ru") == 1
    assert "пароль" in sent[-1][1] and not os.path.exists(tmp_path / "bk" / "Секрет")
    J.save_password(job["id"], "pw")
    assert S.run_scheduled(job["id"], jp, lp, lambda t, b: sent.append((t, b)), "ru") == 0
    snap = B.list_snapshots(str(tmp_path / "bk" / "Секрет"))[0].path
    assert B.is_encrypted(snap) and B.verify(snap, password="pw")[1] == []
    J.save_password(job["id"], "другой")                            # пароль не подходит к набору
    assert S.run_scheduled(job["id"], jp, lp, lambda t, b: sent.append((t, b)), "en") == 1
    assert "password" in sent[-1][1]


def test_selected_days_schedule(tmp_path):
    import datetime as dt
    now = dt.datetime(2026, 12, 17, 12, 0)
    s = {"mode": "custom", "repeat": "dates", "hour": 3, "minute": 30,
         "dates": ["2026-12-20", "2026-12-18", "bad", "2026-12-18", "2026-12-01"]}
    n = S.normalize(s)
    assert n["dates"] == ["2026-12-01", "2026-12-18", "2026-12-20"]
    assert S.future_dates(n, now) == ["2026-12-18", "2026-12-20"]
    assert S.check(n, now) is None
    assert S.check(dict(n, dates=[]), now) == "date"
    assert S.check(dict(n, dates=["2026-12-01"]), now) == "past"
    # одна строка OnCalendar на каждый будущий день
    assert S.on_calendar_all(dict(n, dates=["2026-12-18", "2026-12-20"]), now) == ["2026-12-18 03:30:00", "2026-12-20 03:30:00"]
    txt = S.timer_text({"name": "x", "schedule": dict(n, dates=["2999-01-01", "2999-01-05"])})
    assert txt.count("OnCalendar=") == 2 and "OnCalendar=2999-01-05 03:30:00" in txt
    key, p = S.describe(dict(n, dates=["2999-01-05"]))
    assert key == "bk_sch_dates" and p["n"] == "1" and p["date"] == "05.01.2999"
    # пора ли запускаться: в выбранный день и позже (пропущенный), но не повторно
    d18 = dt.date(2026, 12, 18)
    assert not S.is_due(n, 0, dt.date(2026, 11, 30))
    assert S.is_due(n, 0, d18)
    last = int(dt.datetime(2026, 12, 18, 3, 31).timestamp())
    assert not S.is_due(dict(n, dates=["2026-12-18"]), last, d18)
    assert S.is_due(dict(n, dates=["2026-12-18", "2026-12-20"]), last, dt.date(2026, 12, 21))
    assert len(S.normalize({"dates": ["2030-01-%02d" % (i % 28 + 1) for i in range(500)]})["dates"]) <= 28
