import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import proc_logic as P  # noqa: E402


def test_parse_meminfo():
    m = P.parse_meminfo("MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\nSwapTotal: 200 kB\nSwapFree: 150 kB\n")
    assert m == {"total": 1024000, "available": 409600, "used": 614400, "swap_total": 204800, "swap_used": 51200}


def test_parse_stat_with_spaces_in_name():
    st = P._parse_stat("42 (Web Content (x)) S 7 1 1 0 -1 0 0 0 0 0 10 5 0 0 20 0 1 0 1 1 1")
    assert st == ("Web Content (x)", 7, 15)


def test_read_own_process_and_grouping():
    procs = P.read_procs()
    me = next(p for p in procs if p.pid == os.getpid())
    assert me.uid == os.getuid() and me.mem > 0
    groups = P.group_procs(procs)
    mine = [g for g in groups if os.getpid() in g.pids][0]
    assert mine.protected                       # свой процесс и родителей трогать нельзя
    assert groups == sorted(groups, key=lambda g: -g.mem)


def test_cannot_terminate_system_or_other():
    p = P.Proc(1, 0, "systemd", 0, 1, 1)
    assert P.can_terminate(p, 1000, 99, [p]) == "system"
    q = P.Proc(500, 1, "foo", 0, 1, 1)
    assert P.can_terminate(q, 1000, 99, [q]) == "other"
    g = P.Proc(600, 1, "gnome-shell", 1000, 1, 1)
    assert P.can_terminate(g, 1000, 99, [g]) == "system"
    ok = P.Proc(700, 1, "foo", 1000, 1, 1)
    assert P.can_terminate(ok, 1000, 99, [ok]) is None


def test_terminate_real_child_process():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        time.sleep(0.3)
        procs = P.read_procs()
        me = next(p for p in procs if p.pid == child.pid)
        g = P.Group(P.display_name(me), [child.pid], me.mem, 0, 1, True, False)
        assert P.alive(g) == 1
        sent, denied = P.terminate(g, signal.SIGTERM)
        assert (sent, denied) == (1, 0)
        child.wait(timeout=5)
        assert P.alive(g) == 0
    finally:
        if child.poll() is None:
            child.kill()


def test_terminate_refuses_changed_name_and_self():
    g = P.Group("definitely-not-this", [os.getpid()], 0, 0, 1, True, False)
    assert P.terminate(g) == (0, 0)             # имя не совпало - не трогаем
    mine = P.display_name(next(p for p in P.read_procs() if p.pid == os.getpid()))
    g2 = P.Group(mine, [os.getpid()], 0, 0, 1, True, False)
    assert P.terminate(g2) == (0, 1)            # себя - отказ


def test_cpu_percent():
    a = P.Proc(5, 1, "x", 1000, 10, 100)
    b = P.Proc(5, 1, "x", 1000, 10, 100 + P.HZ)    # за 2 секунды - одна секунда процессора = 50%
    g = P.group_procs([b], prev={5: a.ticks}, dt=2.0, own_uid=1000, own_pid=99)[0]
    assert abs(g.cpu - 50.0) < 0.01


def test_app_index_and_grouping_by_friendly_name(tmp_path):
    d = tmp_path / "apps"
    d.mkdir()
    (d / "org.gnome.Calculator.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Calculator\nName[ru]=Калькулятор\nIcon=calc\nExec=gnome-calculator %U\n")
    (d / "google-chrome.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Google Chrome\nIcon=chrome\nExec=/usr/bin/google-chrome-stable %U\n"
        "StartupWMClass=Google-chrome\n")
    (d / "hidden.desktop").write_text("[Desktop Entry]\nType=Application\nName=Hid\nNoDisplay=true\nExec=hid\n")
    idx = P.build_app_index((str(d),), "ru")
    assert idx["gnome-calculator"] == ("Калькулятор", "calc")
    assert idx["org.gnome.calculator"] == ("Калькулятор", "calc") and "hid" not in idx
    procs = [P.Proc(10, 1, "gnome-calculato", 1000, 50, 1, ["/usr/bin/gnome-calculator"]),
             P.Proc(20, 1, "chrome", 1000, 300, 1, ["/opt/google/chrome/chrome"]),
             P.Proc(21, 20, "chrome_crashpad", 1000, 20, 1, ["/opt/google/chrome/chrome_crashpad_handler"]),
             P.Proc(30, 1, "mystery", 1000, 10, 1, ["mystery"])]
    gs = {g.label: g for g in P.group_procs(procs, own_uid=1000, own_pid=999, index=idx)}
    assert gs["Калькулятор"].icon == "calc" and gs["Калькулятор"].pids == [10]
    assert gs["mystery"].title == ""
    assert gs["Google Chrome"].pids == [20, 21] and gs["Google Chrome"].mem == 320


def test_members_listed_sorted():
    a = P.Proc(5, 1, "x", 1000, 10, 100)
    b = P.Proc(6, 5, "x", 1000, 90, 100 + P.HZ)
    g = P.group_procs([a, b], prev={5: 100, 6: 100}, dt=1.0, own_uid=1000, own_pid=99)[0]
    assert [m[0] for m in g.members] == [6, 5] and abs(g.members[0][3] - 100.0) < 0.01


def test_describe():
    gjs = P.Proc(1, 0, "gjs", 1, 1, 1, ["/usr/bin/gjs", "/usr/share/ext/ding@x.com/ding.js", "-d"])
    assert P.describe(gjs) == "ding@x.com/ding.js"
    ch = P.Proc(2, 0, "chrome", 1, 1, 1, ["/opt/chrome/chrome", "--type=renderer", "--foo"])
    assert P.describe(ch) == "--type=renderer"
    assert P.describe(P.Proc(3, 0, "x", 1, 1, 1, ["/usr/bin/x"])) == "/usr/bin"
    assert P.describe(P.Proc(4, 0, "x", 1, 1, 1, [])) == ""
