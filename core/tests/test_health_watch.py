from core import health_watch as HW

REASONS = {"hot": "высокая температура", "smart_failing": "SMART сообщает о неисправности"}


def grp(health="ok", why=(), temp=40, dev="/dev/sda", name="Диск"):
    return {"name": name, "devices": [dev], "health": health, "why": list(why), "temp": temp, "volumes": []}


def run(tmp_path, groups, now, lang="ru"):
    sent = []
    HW.check(groups, REASONS, lang, str(tmp_path / "s.json"), lambda t, b: sent.append((t, b)), now)
    return sent


def test_quiet_when_healthy_and_first_seen(tmp_path):
    assert run(tmp_path, [grp()], 1000) == []
    assert run(tmp_path, [grp()], 2000) == []


def test_overheat_notifies_once_then_waits(tmp_path):
    run(tmp_path, [grp()], 1000)
    s = run(tmp_path, [grp("warn", ["hot"], 75)], 2000)
    assert len(s) == 1 and "высокая температура" in s[0][1] and "75" in s[0][1]
    assert run(tmp_path, [grp("warn", ["hot"], 76)], 3000) == []            # не повторяем, пока диск горячий
    run(tmp_path, [grp()], 4000)                                            # остыл
    assert run(tmp_path, [grp("warn", ["hot"], 75)], 5000) == []            # снова горячий, но пауза не прошла
    assert len(run(tmp_path, [grp()], 5000 + HW.COOLDOWN) + run(tmp_path, [grp("warn", ["hot"], 75)], 5001 + HW.COOLDOWN)) == 1


def test_failing_notifies_immediately_with_advice(tmp_path):
    run(tmp_path, [grp()], 1000)
    run(tmp_path, [grp("warn", ["hot"])], 1100)
    s = run(tmp_path, [grp("bad", ["smart_failing"])], 1200)
    assert len(s) == 1 and "резервную копию" in s[0][1]


def test_first_sight_of_bad_disk_speaks(tmp_path):
    assert len(run(tmp_path, [grp("bad", ["smart_failing"])], 1000, "en")) == 1


def test_other_group_and_unknown_are_ignored(tmp_path):
    other = {"name": "", "devices": [], "health": "unknown", "why": [], "volumes": []}
    assert run(tmp_path, [other, grp("unknown")], 1000) == []


def test_all_languages_have_texts():
    assert all(len(v) == 4 for v in HW.MSG.values()) and len(HW.MSG) == 10


def test_config_notify_default_and_switch():
    from core import widget_status as W
    assert W.load_config_from({})["notify"] is True
    assert W.load_config_from({"notify": False})["notify"] is False
