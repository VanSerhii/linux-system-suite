import json
import urllib.parse

from core import bugreport as B

CTX = {"home": "/home/serhii", "names": ["serhii"], "full": "Serhii Ivanov", "host": "Latitude-5410"}

PERSONAL = ["serhii", "Ivanov", "Latitude-5410", "someone", "192.168.1.77", "bc:e9:2f:ea:8a:aa", "ABCDEF123456789012345678",
            "Мои фото", "фото програмы", "secretpass", "5f3b76ee-d407-4c42-b0a1-c499f0684012", "S5Y1NX0R123456A", "Windows 11/Users"]


def test_redact_removes_everything_personal():
    text = "\n".join([
        "open /home/serhii/Documents/Мои фото/a.jpg: Permission denied",
        "ERR /run/media/serhii/Windows 11/Users/x.txt: Read-only file system",
        "user serhii on Latitude-5410 mail someone@example.com",
        "ip 192.168.1.77 mac bc:e9:2f:ea:8a:aa",
        "token=ABCDEF123456789012345678 password: secretpass",
        "Отправляю в облако «фото програмы»…",
        "uuid 5f3b76ee-d407-4c42-b0a1-c499f0684012 Serial Number: S5Y1NX0R123456A",
        "see https://drive.google.com/drive/folders/1AbC?usp=sharing now",
        "Serhii Ivanov wrote ~/Pictures/private/x.png",
    ])
    out = B.redact(text, CTX)
    for bad in PERSONAL:
        assert bad not in out, (bad, out)
    assert "Permission denied" in out and "Read-only file system" in out       # смысл ошибки сохранён
    assert "drive.google.com" in out


def test_redact_keeps_system_paths_and_plain_words():
    t = 'File "/usr/lib/linux-system-suite/core/backup_cli.py", line 5 on /dev/sda1 and /var/backups/linux-system-suite/x.sfdisk and 3/4'
    assert B.redact(t, CTX) == t
    assert B.redact("channel and bannerline", dict(CTX, names=["ann"])) == "channel and bannerline"


def test_collect_uses_logs_and_stays_clean(tmp_path):
    sd = tmp_path
    (sd / "launch.log").write_text(
        "Traceback (most recent call last):\n  File \"/usr/lib/linux-system-suite/app/x.py\", line 1, in f\n"
        "    open('/home/serhii/секрет.txt')\nFileNotFoundError: [Errno 2] No such file: '/home/serhii/секрет.txt'\n"
        "(python3:1): Gtk-WARNING **: something about serhii\n")
    (sd / "jobs.log").write_text(
        "\n=== 2026-12-19 16:00:00 | Копия «Мои фото» | rc=1\n$ python3 backup_cli.py backup {\"pw\": \"secretpass\"}\n"
        "ERR /home/serhii/a.txt: Permission denied\nok line\n"
        "\n=== 2026-12-19 17:00:00 | Другое | rc=0\n$ x\nfine\n")
    (sd / "actions.jsonl").write_text(json.dumps({"t": 1766160000, "kind": "job", "title": "Мои фото", "status": "fail",
                                                 "detail": "failed for serhii"}) + "\n")
    r = B.collect(CTX, str(sd), ["GTK: 4.20"], "ru")
    for bad in ("serhii", "секрет", "Мои фото", "secretpass", "backup_cli.py backup"):
        assert bad not in r, (bad, r)
    assert "FileNotFoundError" in r and "Permission denied" in r and "GTK: 4.20" in r and "rc=1" in r
    assert "fine" not in r and B.has_problems(r)
    assert "Program: Linux System Suite" in r


def test_no_logs_means_no_problems(tmp_path):
    r = B.collect(CTX, str(tmp_path))
    assert not B.has_problems(r) and "== System ==" in r


def test_recorded_exception_goes_to_report(tmp_path):
    try:
        raise ValueError("boom in /home/serhii/x")
    except ValueError as e:
        B.record_exception(ValueError, e, e.__traceback__, str(tmp_path / B.ERRORS_LOG))
    r = B.collect(CTX, str(tmp_path))
    assert "ValueError: boom" in r and "serhii" not in r


def test_issue_url_points_to_github_and_has_no_email():
    big = "line\n" * 5000
    u = B.issue_url(big, "мой текст")
    p = urllib.parse.urlparse(u)
    assert p.netloc == "github.com" and p.path.endswith("/issues/new") and B.appid.REPO in p.path
    body = urllib.parse.parse_qs(p.query)["body"][0]
    assert "мой текст" in body and "Ctrl+V" in body
    assert not hasattr(B, "EMAIL") and "@" not in u


def test_issue_url_stays_short_with_cyrillic():
    """Слишком длинный адрес сайты отвергают: кириллица в URL раздувается в 6 раз."""
    rep = "== Ошибки программы ==\n" + "\n".join(f"Ошибка номер {i}: что-то пошло не так в окне" for i in range(900))
    u = B.issue_url(rep, "описание")
    assert len(u) < 5000, len(u)
    assert "%D0" in u
