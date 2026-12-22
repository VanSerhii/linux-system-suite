"""Облачные копии: безопасность параметров и логика на поддельном rclone (настоящего облака в тестах нет)."""
import json
import os
import stat
import sys

import pytest

from core import cloud as K
from core import cloud_run as R

FAKE = '''#!/usr/bin/env python3
import json, os, sys
log = os.environ["FAKE_LOG"]
args = sys.argv[1:]
with open(log, "a") as fh:
    fh.write(json.dumps({"argv": args, "env": {k: v for k, v in os.environ.items() if k.startswith("RCLONE_CONFIG_")}}) + "\\n")
cmd = args[0]
if cmd == "obscure":
    print("OBS_" + sys.stdin.read()[::-1])
elif cmd == "sync":
    if "BADSRC" in args[1]:
        sys.stderr.write(json.dumps({"level": "error", "msg": "Failed to sync: boom"}) + "\\n")
        sys.exit(1)
    for b in (0, 50, 100):
        sys.stderr.write(json.dumps({"level": "notice", "stats": {"bytes": b, "totalBytes": 100}}) + "\\n")
elif cmd == "copyto":
    if args[2].endswith(".part"):
        open(args[2], "w").write("IMG")
    if args[1].endswith(".imginfo.json") and os.environ.get("FAKE_NOMETA"):
        sys.stderr.write(json.dumps({"level": "error", "msg": "Failed to copyto: not found"}) + "\\n")
        sys.exit(1)
    for b in (0, 100):
        sys.stderr.write(json.dumps({"level": "notice", "stats": {"bytes": b, "totalBytes": 100}}) + "\\n")
elif cmd == "lsjson":
    print(json.dumps([{"Name": "a.img.gz", "Size": 5}, {"Name": "a.img.gz.imginfo.json", "Size": 1}, {"Name": "x.txt", "Size": 2}]))
elif cmd == "lsf":
    for v in os.environ.get("FAKE_VERSIONS", "").split(","):
        if v:
            print(v + "/")
elif cmd == "lsd":
    if os.environ.get("FAKE_FAIL"):
        sys.stderr.write("Failed to lsd: auth error\\n")
        sys.exit(3)
elif cmd == "authorize":
    print("If your browser doesn't open automatically go to: http://127.0.0.1:53682/auth?state=abc")
    print("Paste the following into your remote machine --->")
    print(json.dumps({"access_token": "AT", "refresh_token": "RT"}))
    print("<---End paste")
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    b.mkdir()
    exe = b / "rclone"
    exe.write_text(FAKE)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "calls.log"))
    return tmp_path


def calls(tmp):
    p = tmp / "calls.log"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def job(tmp, encrypt=True, keep=2):
    src = tmp / "docs"
    src.mkdir(exist_ok=True)
    return {"id": "j1", "name": "Docs", "sources": [str(src)], "excludes": [".cache", "*.tmp"],
            "cloud": dict(K.new_cloud("acct_0123abcd", "Backups/Docs", encrypt, keep))}


def test_folder_and_params_validation():
    assert K.safe_folder("/Backups/My docs/") == "Backups/My docs"
    for bad in ("", "..", "a/../b", "a:b", "x\ny"):
        with pytest.raises(K.CloudError):
            K.safe_folder(bad)
    assert K.check_params("sftp", {"host": "nas.local", "user": "u"})["port"] == "22"
    for p in ({"host": "a b", "user": "u"}, {"host": "x", "user": ""}, {"host": "x", "user": "u", "port": "99999"}):
        with pytest.raises(K.CloudError):
            K.check_params("ftp", p)
    with pytest.raises(K.CloudError):
        K.check_params("mega", {"user": "a@b.c", "pass": "p\nq"})


def test_account_conf_is_private_and_secrets_obscured(fake):
    conf, acc = str(fake / "rclone.conf"), str(fake / "acc.json")
    sec = K.section_for("ftp", {"host": "ftp.example.org", "user": "bob", "pass": "s3cret"})
    aid = K.add_account("ftp", "Мой FTP", sec, conf, acc)
    assert stat.S_IMODE(os.stat(conf).st_mode) == 0o600
    text = open(conf, encoding="utf-8").read()
    assert "s3cret" not in text and "OBS_" in text and f"[{aid}]" in text
    assert K.load_accounts(acc)[0]["label"] == "Мой FTP"
    # пароль ушёл в rclone через stdin, а не в аргументы
    assert all("s3cret" not in " ".join(c["argv"]) for c in calls(fake))
    K.remove_account(aid, conf, acc)
    assert aid not in open(conf, encoding="utf-8").read() and K.load_accounts(acc) == []


def test_backup_encrypted_uses_env_not_argv(fake, monkeypatch):
    j = job(fake)
    done = []
    r = R.backup(j, "МойПароль", cb=lambda a, b: done.append(a), conf=str(fake / "c.conf"), now=0)
    cs = calls(fake)
    sync = [c for c in cs if c["argv"][0] == "sync"][0]
    assert sync["argv"][2].startswith("ussc:current/docs") and "--backup-dir" in sync["argv"]
    assert all("МойПароль" not in " ".join(c["argv"]) for c in cs)                       # пароль не в командной строке
    assert sync["env"]["RCLONE_CONFIG_USSC_TYPE"] == "crypt"
    assert sync["env"]["RCLONE_CONFIG_USSC_PASSWORD"] == "OBS_" + "МойПароль"[::-1]
    assert sync["env"]["RCLONE_CONFIG_USSC_REMOTE"] == "acct_0123abcd:Backups/Docs"
    assert "--exclude" in sync["argv"] and ".cache/**" in sync["argv"]
    assert done[-1] == 100 and 50 in done and r["errors"] == []


def test_backup_without_password_refused(fake):
    with pytest.raises(K.CloudError):
        R.backup(job(fake), "", conf=str(fake / "c.conf"))


def test_backup_plain_target_and_failure(fake):
    j = job(fake, encrypt=False)
    R.backup(j, "", conf=str(fake / "c.conf"), now=0)
    sync = [c for c in calls(fake) if c["argv"][0] == "sync"][0]
    assert sync["argv"][2].startswith("acct_0123abcd:Backups/Docs/current/docs") and not [k for k in sync["env"] if "USSC" in k]
    bad = fake / "BADSRC"
    bad.mkdir()
    j["sources"] = [str(bad)]
    with pytest.raises(K.CloudError, match="boom"):
        R.backup(j, "", conf=str(fake / "c.conf"))


def test_prune_keeps_newest_and_ignores_foreign_names(fake, monkeypatch):
    monkeypatch.setenv("FAKE_VERSIONS", "2026-01-01_00-00-00,2026-01-02_00-00-00,2026-01-03_00-00-00,notes,2026-01-04_00-00-00")
    R.backup(job(fake, encrypt=False, keep=2), "", conf=str(fake / "c.conf"))
    purged = [c["argv"][1] for c in calls(fake) if c["argv"][0] == "purge"]
    assert purged == ["acct_0123abcd:Backups/Docs/versions/2026-01-01_00-00-00", "acct_0123abcd:Backups/Docs/versions/2026-01-02_00-00-00"]
    assert K.versions_to_prune(["a", "2026-01-01_00-00-00"], 5) == []


def test_cancel_stops(fake):
    with pytest.raises(R.Cancelled):
        R.backup(job(fake, encrypt=False), "", cancel=lambda: True, conf=str(fake / "c.conf"))


def test_restore_command_is_restricted(fake):
    with pytest.raises(K.CloudError):
        K.restore_command("ussc:", "/x", "../../etc")
    cmd = K.restore_command("ussc:", "/home/u/Back", "versions/2026-01-01_00-00-00")
    assert cmd[1] == "copy" and cmd[2] == "ussc:versions/2026-01-01_00-00-00"
    R.restore(job(fake), "pw", "/home/u/Back", "current", conf=str(fake / "c.conf"))
    assert any(c["argv"][0] == "copy" for c in calls(fake))
    with pytest.raises(K.CloudError):
        R.restore(job(fake), "pw", "relative/dir")


def test_test_account_and_authorize(fake, monkeypatch):
    assert R.test_account("acct_0123abcd", str(fake / "c.conf")) == ""
    monkeypatch.setenv("FAKE_FAIL", "1")
    assert "auth error" in R.test_account("acct_0123abcd", str(fake / "c.conf"))
    assert R.test_account("../x") == "account"
    urls = []
    tok = R.authorize("drive", urls.append)
    assert json.loads(tok)["access_token"] == "AT" and urls and urls[0].startswith("http://127.0.0.1:53682")
    sec = K.section_for("drive", {}, tok)
    assert sec["scope"] == "drive.file" and sec["type"] == "drive"
    assert any(c["argv"][:2] == ["authorize", "drive"] and len(c["argv"]) == 3 for c in calls(fake))        # + base64-параметры
    with pytest.raises(K.CloudError):
        R.authorize("mega")


def test_parsers():
    assert K.parse_stats('{"stats":{"bytes":5,"totalBytes":10}}') == (5, 10)
    assert K.parse_stats("not json") is None and K.parse_stats('{"x":1}') is None
    assert K.log_error('{"level":"error","msg":"bad"}') == "bad" and K.log_error('{"level":"info","msg":"x"}') == ""
    assert K.parse_token(["x", "--->", '{"access_token":"a"}', "<---End paste"]) != ""
    assert K.parse_token(["junk"]) == ""
    assert K.validate({"on": True, "account": "nope", "folder": "x"}) == "account"
    assert K.validate({"on": False}) is None
    assert K.labels(["/a/docs", "/b/docs"]) == [("/a/docs", "docs"), ("/b/docs", "docs_2")]


def test_password_file_private(tmp_path):
    assert K.save_password("j1", "pw", str(tmp_path / "keys"))
    assert K.load_password("j1", str(tmp_path / "keys")) == "pw"
    assert stat.S_IMODE(os.stat(tmp_path / "keys" / "j1.cloud.key").st_mode) == 0o600
    K.delete_password("j1", str(tmp_path / "keys"))
    assert K.load_password("j1", str(tmp_path / "keys")) == ""
    _ = sys


def test_job_validation_cloud_only(tmp_path):
    from core import backup_jobs as J
    src = tmp_path / "s"
    src.mkdir()
    cl = K.new_cloud("acct_0123abcd", "Backups/x")
    j = J.new_job("X", [str(src)], "", cloud=cl)
    assert J.validate(j) is None                                   # копия только в облаке: папка назначения не нужна
    j["cloud"] = dict(cl, account="bad")
    assert J.validate(j) == "cloud_account"
    j["cloud"] = None
    assert J.validate(j) == "dest"


def test_scheduled_run_cloud_only(fake):
    from core import backup_jobs as J
    from core import schedule as S
    src = fake / "docs"
    src.mkdir()
    j = J.new_job("Docs", [str(src)], "", cloud=K.new_cloud("acct_0123abcd", "B/Docs", encrypt=False))
    j["schedule"] = {"mode": "daily", "hour": 3, "minute": 0, "dow": 0}
    jobs, log, notes = str(fake / "jobs.json"), str(fake / "log.json"), []
    assert J.save([j], jobs)
    rc = S.run_scheduled(j["id"], jobs_path=jobs, log_path=log, notifier=lambda t, b: notes.append((t, b)), lang="en")
    assert rc == 0 and notes and "failed" not in notes[0][0].lower()
    assert any(c["argv"][0] == "sync" for c in calls(fake))
    # зашифрованное облачное задание без сохранённого пароля не запускается
    j2 = J.new_job("Enc", [str(src)], "", cloud=K.new_cloud("acct_0123abcd", "B/Enc", encrypt=True))
    j2["schedule"] = dict(j["schedule"])
    J.save([j2], jobs)
    notes.clear()
    assert S.run_scheduled(j2["id"], jobs_path=jobs, log_path=log, notifier=lambda t, b: notes.append((t, b)), lang="en") == 1


def test_cloud_images(fake, monkeypatch):
    from core import cloud_images as CI
    c = CI.make("acct_0123abcd", "Img", True)
    assert c["salt"] == "" and CI.check(c) == ""
    img = fake / "d.img.gz"
    img.write_text("x")
    (fake / "d.img.gz.imginfo.json").write_text("{}")
    seen = []
    CI.upload(c, "pw", str(img), lambda a, b: seen.append(a))
    cp = [x for x in calls(fake) if x["argv"][0] == "copyto"]
    assert len(cp) == 2 and cp[0]["argv"][2].endswith("images/d.img.gz") and seen[-1] == 100
    assert "pw" not in json.dumps([x["argv"] for x in calls(fake)])
    assert [i["name"] for i in CI.list_images(c, "pw")] == ["a.img.gz"]       # описание и посторонние файлы не показываем
    dest = fake / "out"
    dest.mkdir()
    monkeypatch.setenv("FAKE_NOMETA", "1")                                      # нет описания в облаке - это не ошибка
    out = CI.download(c, "pw", "a.img.gz", str(dest))
    assert os.path.isfile(out) and not os.path.exists(out + ".part")
    with pytest.raises(K.CloudError):                                           # существующий файл не затираем
        CI.download(c, "pw", "a.img.gz", str(dest))
    for bad in ("../x.img", "a/b.img", ".hid", ""):
        with pytest.raises(K.CloudError):
            CI.download(c, "pw", bad, str(dest))
    with pytest.raises(K.CloudError):
        CI.upload(c, "", str(img))                                              # шифрование без пароля


def test_cli_progress_accepts_both_callback_shapes(capsys):
    from core import backup_cli
    cb = backup_cli._progress()
    cb(10, 100)                    # облако: (сделано, всего)
    cb(20, 100, "key")             # локальные копии: (сделано, всего, ключ)
    assert capsys.readouterr().out.split() == ["PROGRESS", "10", "PROGRESS", "20"]


def test_detailed_stats_and_info(fake):
    line = json.dumps({"stats": {"bytes": 10, "totalBytes": 100, "transfers": 3, "totalTransfers": 12, "eta": 42, "speed": 2048.5}})
    d = K.parse_stats_full(line)
    assert d == {"bytes": 10, "total": 100, "files": 3, "files_total": 12, "eta": 42, "speed": 2048}
    assert K.parse_stats_full(json.dumps({"stats": {"bytes": 1, "eta": None}}))["eta"] == -1
    assert K.parse_stats_full("junk") is None
    got = []
    R.backup(job(fake, encrypt=False), "", None, None, info=got.append)          # у поддельного rclone нет файлов: просто не падаем
    assert "--fast-list" in K.COMMON


def test_ui_progress_text_helpers():
    from app import cloud_text as D
    assert D.parse_info("INFO 3 12 42 2048") == {"files": 3, "files_total": 12, "eta": 42, "speed": 2048}
    assert D.parse_info("INFO x") is None
    t = D.progress_text(18, {"files": 3, "files_total": 12, "eta": 125, "speed": 2048})
    assert t.startswith("18%") and "9" in t and "12" in t


def test_critical_log_line_is_error_text():
    line = json.dumps({"level": "critical", "msg": "Failed to sync: directory not found", "source": "x"})
    assert K.log_error(line) == "Failed to sync: directory not found"


def test_raw_text_hides_secrets_and_unwraps_json():
    assert K.raw_text(json.dumps({"level": "notice", "msg": "hello"})) == "hello"
    assert "abc123" not in K.raw_text("password=abc123 failed")


def test_old_cloud_run_counts_for_widget(tmp_path):
    from core import widget_status as W
    p = tmp_path / "jobs.json"
    p.write_text(json.dumps([{"id": "a", "name": "n", "sources": ["/x"], "dest": "", "last_cloud": "19.12.2026 15:49"}]))
    assert W.backup_summary(str(p))["state"] == "ok"


def test_silent_failure_shows_last_raw_line(tmp_path):
    exe = tmp_path / "rc"
    exe.write_text("#!/bin/sh\necho 'Failed to create file system for x: bad token' >&2\nexit 1\n")
    exe.chmod(0o755)
    with pytest.raises(K.CloudError) as e:
        R._stream([str(exe)], dict(os.environ), lambda *_a: None, None)
    assert "bad token" in str(e.value)
