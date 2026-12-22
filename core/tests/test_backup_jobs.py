import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import backup_jobs as J  # noqa: E402


def test_validate_and_roundtrip(tmp_path):
    src = tmp_path / "Docs"
    src.mkdir()
    j = J.new_job("Мои документы", [str(src)], str(tmp_path / "bk"), keep=99)
    assert j["keep"] == 60 and J.validate(j) is None
    assert J.validate({**j, "name": " "}) == "name" and J.validate({**j, "name": "a/b"}) == "name"
    assert J.validate({**j, "sources": []}) == "sources" and J.validate({**j, "sources": ["rel"]}) == "sources"
    assert J.validate({**j, "dest": "rel"}) == "dest"
    assert J.validate({**j, "dest": str(src)}) == "inside"                 # копия внутри источника
    p = str(tmp_path / "c" / "jobs.json")
    assert J.load(p) == [] and J.save([j], p) and J.load(p) == [j]
    open(p, "w").write("{ битый")
    assert J.load(p) == []


def test_cli_backup_verify_restore(tmp_path):
    src = tmp_path / "Docs"
    src.mkdir()
    (src / "a.txt").write_text("hello")
    (src / "b.txt").write_text("world" * 1000)
    j = J.new_job("job", [str(src)], str(tmp_path / "bk"), keep=3)

    def run(script):
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60).stdout.splitlines()

    out = J.parse_output(run(J.backup_script(j)))
    assert out["rc"] == "0" and out["files"] == 2 and out["new"] == 5005 and os.path.isdir(out["snap"])
    v = J.parse_output(run(J.cli_script("verify", {"snap": out["snap"], "deep": True})))
    assert v["rc"] == "0" and v["verified"] == 2 and v["problems"] == []
    r = J.parse_output(run(J.cli_script("restore", {"snap": out["snap"], "target": str(tmp_path / "r"), "sub": "Docs"})))
    assert r["rc"] == "0" and (tmp_path / "r" / "a.txt").read_text() == "hello"
    bad = J.parse_output(run(J.cli_script("backup", {"sources": [str(tmp_path / "нет")], "dest": str(tmp_path / "bk"),
                                                    "name": "x"})))
    assert bad["rc"] == "1" and bad["errors"]
    assert json.loads(json.dumps(j)) == j


def test_cli_sigterm_cleans_partial_copy(tmp_path):
    import signal
    import time
    src = tmp_path / "Big"
    src.mkdir()
    for i in range(40):
        (src / f"f{i}.bin").write_bytes(os.urandom(2 * 1024 * 1024))
    j = J.new_job("job", [str(src)], str(tmp_path / "bk"))
    p = subprocess.Popen(["bash", "-c", "exec " + J.backup_script(j)], stdout=subprocess.PIPE, text=True)
    for line in p.stdout:                                      # ждём начала копирования
        if line.startswith("PROGRESS"):
            break
    p.send_signal(signal.SIGTERM)
    out = p.stdout.read()
    p.wait(timeout=30)
    assert "CANCELLED" in out and p.returncode == 130
    time.sleep(0.1)
    base = tmp_path / "bk" / "job"
    assert [n for n in os.listdir(base) if n.startswith(".partial") or n[:2] == "20"] == []


# ---------------- сжатие и шифрование в заданиях ----------------
def test_validate_comp_and_encryption_rules():
    import os as _os
    from core import backup_codec as C
    job = J.new_job("n", ["/home/u/Docs"], "/media/u/disk", 5, [], comp="xz", encrypt=True)
    assert J.validate(job) in (None, "nocrypto")
    if C.have_crypto():
        assert J.validate(job) is None
        job["schedule"] = {"mode": "daily", "hour": 3, "minute": 0, "dow": 0}
        assert J.validate(job) == "enc_sched"                       # по расписанию пароль нужно запомнить
        job["remember"] = True
        assert J.validate(job) is None
    job["comp"] = "rar"
    assert J.validate(job) == "comp"
    assert J.new_job("n", ["/a"], "/b", encrypt=False, remember=True)["remember"] is False
    assert _os.path.isabs(J.CLI)


def test_saved_password_is_private_and_deletable(tmp_path):
    import stat
    folder = str(tmp_path / "keys")
    assert J.load_password("abc", folder) == ""
    assert J.save_password("abc", "пароль", folder)
    p = tmp_path / "keys" / "abc.key"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and stat.S_IMODE((tmp_path / "keys").stat().st_mode) == 0o700
    assert J.load_password("abc", folder) == "пароль"
    J.delete_password("abc", folder)
    assert J.load_password("abc", folder) == ""
    J.delete_password("abc", folder)                                # повторное удаление не падает


def test_pwfile_is_read_once_and_removed(tmp_path, monkeypatch):
    import os as _os
    import stat
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    path = J.write_pwfile("секрет")
    assert stat.S_IMODE(_os.stat(path).st_mode) == 0o600
    assert J.read_pwfile(path) == "секрет" and not _os.path.exists(path)
    script = J.backup_script(J.new_job("n", ["/a"], "/b", comp="zlib"), "/run/x")
    assert "секрет" not in script and "/run/x" in script and '"comp": "zlib"' in script


def test_parse_output_new_fields():
    r = J.parse_output(["STAT 3 100 50 1 20", "BADPASS", "RC=1"])
    assert r["stored"] == 20 and r["badpass"] is True and r["rc"] == "1"
    assert "stored" not in J.parse_output(["STAT 3 100 50 1"])


def test_cli_end_to_end_encrypted(tmp_path, monkeypatch):
    import json as _json
    import os as _os
    import subprocess
    import sys as _sys
    from core import backup_codec as C
    if not C.have_crypto():
        return
    src = tmp_path / "Docs"
    src.mkdir()
    (src / "a.txt").write_text("тайна " * 1000)
    env = dict(_os.environ, XDG_RUNTIME_DIR=str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))

    def run(cmd, args, pw):
        a = dict(args)
        if pw is not None:
            a["pwfile"] = J.write_pwfile(pw)
        out = subprocess.run([_sys.executable, "-I", J.CLI, cmd, _json.dumps(a)], capture_output=True, text=True, env=env)
        assert not [f for f in _os.listdir(tmp_path) if f.startswith("uss-pw-")]       # файл с паролем удалён
        return J.parse_output(out.stdout.splitlines())
    job = J.new_job("Доки", [str(src)], str(tmp_path / "bk"), 3, [], comp="zlib", encrypt=True)
    args = {"sources": job["sources"], "dest": job["dest"], "name": "Доки", "excludes": [], "keep": 3, "comp": "zlib"}
    r = run("backup", args, "pw1")
    assert r["rc"] == "0" and r["files"] == 1 and r["stored"] < r["new"]
    snap = r["snap"]
    assert run("verify", {"snap": snap, "deep": True}, "pw1")["verified"] == 1
    assert run("verify", {"snap": snap}, "bad")["badpass"] is True
    assert run("verify", {"snap": snap}, None)["badpass"] is True
    r = run("restore", {"snap": snap, "target": str(tmp_path / "out")}, "pw1")
    assert r["rc"] == "0" and (tmp_path / "out" / "Docs" / "a.txt").read_text() == "тайна " * 1000
