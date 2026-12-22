import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.runner import Runner, Job, build_argv, DONE, FAILED, CANCELLED


def run(jobs, **kw):
    states, lines = [], []
    r = Runner(on_state=lambda j: states.append((j.title, j.state)),
               on_line=lambda j, l: lines.append(l), **kw)
    for j in jobs:
        r.submit(j)
    assert r.idle.wait(20)
    return r, states, lines


def test_success_and_output():
    j = Job("a", script="echo hi; echo err >&2")
    _, st, lines = run([j])
    assert j.state == DONE and j.rc == 0
    assert set(lines) == {"hi", "err"}


def test_failure_keeps_tail_and_drops_queue():
    a, b = Job("a", script="echo boom >&2; exit 3"), Job("b", script="echo no")
    _, st, lines = run([a, b])
    assert a.state == FAILED and a.rc == 3 and "boom" in a.tail
    assert b.state == CANCELLED and "no" not in lines


def test_continue_when_not_stop_on_error():
    a, b = Job("a", script="exit 1"), Job("b", script="echo ok")
    run([a, b], stop_on_error=False)
    assert b.state == DONE


def test_order():
    js = [Job(str(i), script=f"echo {i}") for i in range(5)]
    _, _, lines = run(js)
    assert lines == [str(i) for i in range(5)]


def test_pipefail():
    j = Job("p", script="false | true")
    run([j])
    assert j.state == FAILED


def test_no_timeout_long_job():
    j = Job("slow", script="sleep 2; echo end")
    run([j])
    assert j.state == DONE


def test_cancel_running():
    j = Job("sl", script="sleep 30")
    r = Runner()
    r.submit(j)
    for _ in range(100):
        if r.current(): break
        time.sleep(0.05)
    time.sleep(0.3)
    t0 = time.time()
    r.cancel_current()
    assert r.idle.wait(10)
    assert j.state == CANCELLED and time.time() - t0 < 5


def test_cancel_kills_children():
    j = Job("tree", script="sleep 30 & wait")
    r = Runner(); r.submit(j); time.sleep(0.5)
    r.cancel_current(); assert r.idle.wait(10)
    assert j.state == CANCELLED


def test_missing_binary():
    j = Job("x", argv=["/nonexistent/prog"])
    run([j])
    assert j.state == FAILED and j.tail


def test_build_argv_root_uses_pkexec(monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    assert build_argv(Job("r", script="true", root=True))[0] == "pkexec"
    try:
        build_argv(Job("r", script="true", root=True), have_pkexec=False)
        assert False
    except FileNotFoundError:
        pass
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    assert build_argv(Job("r", script="true", root=True))[0] == "bash"


def test_log_written_with_command_rc_and_output(tmp_path):
    log = tmp_path / "sub" / "jobs.log"
    j = Job("fail", script="echo out1; echo err1 >&2; exit 7")
    r = Runner(log_path=str(log)); r.submit(j); assert r.idle.wait(10)
    txt = log.read_text(encoding="utf-8")
    assert "| fail | rc=7" in txt and "out1" in txt and "err1" in txt and "exit 7" in txt


def test_stdin_is_closed():
    j = Job("stdin", script="cat; echo after")      # без закрытого stdin завис бы на терминале
    run([j])
    assert j.state == DONE and "after" in j.tail


def test_log_failure_does_not_break(tmp_path):
    bad = tmp_path / "file"; bad.write_text("x")
    j = Job("ok", script="true")
    r = Runner(log_path=str(bad / "x" / "jobs.log")); r.submit(j); assert r.idle.wait(10)
    assert j.state == DONE
